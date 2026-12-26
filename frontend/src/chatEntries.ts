// The chat is a list of entries. These functions take the old list and return a new one; they touch nothing else,
// so chatEntries.test.ts can check them without a browser.

import { readJsonOrNull } from "./describeToolStep";
import type { BestPick, Cart, GenieEvent, Order, OrderPreview, RestaurantInSearch, SavedChatEvent, SearchResponse } from "./types";

export type ToolStep = {
  name: string;
  args: Record<string, any>;
  outcome: "running" | "done" | "refused" | "stopped";
  resultText: string;
};

export type ActivityEntry = { kind: "activity"; steps: ToolStep[]; isFinished: boolean; seconds: number; tokens: number };

export type ChatEntry =
  | { kind: "user"; text: string }
  | { kind: "genie"; text: string }
  | { kind: "status"; text: string }
  | { kind: "problem"; text: string; messageToRetry: string }
  | { kind: "matches"; bestPicks: BestPick[]; restaurants: RestaurantInSearch[] }
  | { kind: "bill"; preview: OrderPreview }
  | { kind: "placed"; order: Order }
  | ActivityEntry;

export type BillState = "ready" | "needs_second_yes" | "cart_changed" | "expired" | "ordered" | "replaced";

const replaceEntryAt = (entries: ChatEntry[], position: number, newEntry: ChatEntry) =>
  entries.map((entry, index) => (index === position ? newEntry : entry));

function findWhereThisTurnStarts(entries: ChatEntry[]): number {
  return entries.findLastIndex((entry) => entry.kind === "user") + 1;
}

export function addGenieEventToChat(entries: ChatEntry[], event: GenieEvent): ChatEntry[] {
  // Order updates can arrive in the middle of a reply, so they don't count as "the last entry".
  const lastPosition = entries.findLastIndex((entry) => entry.kind !== "status");
  const lastEntry = entries[lastPosition];

  if (event.type === "token") {
    if (lastEntry?.kind !== "genie") return [...entries, { kind: "genie", text: event.text }];
    return replaceEntryAt(entries, lastPosition, { ...lastEntry, text: lastEntry.text + event.text });
  }
  if (event.type === "error") {
    const messageTheUserSent = entries.findLast((entry) => entry.kind === "user")?.text ?? "";
    return [...entries, { kind: "problem", text: event.text, messageToRetry: messageTheUserSent }];
  }
  if (event.type === "tool_start") {
    const args = readJsonOrNull<Record<string, any>>(event.args) ?? {};
    const newStep: ToolStep = { name: event.name, args, outcome: "running", resultText: "" };
    if (lastEntry?.kind !== "activity") {
      return [...entries, { kind: "activity", steps: [newStep], isFinished: false, seconds: 0, tokens: 0 }];
    }
    return replaceEntryAt(entries, lastPosition, { ...lastEntry, steps: [...lastEntry.steps, newStep] });
  }

  const activityPosition = entries.findLastIndex((entry) => entry.kind === "activity");
  if (activityPosition < findWhereThisTurnStarts(entries)) return entries; // a reply that used no tools
  const activity = entries[activityPosition] as ActivityEntry;
  if (event.type === "usage") {
    return replaceEntryAt(entries, activityPosition, { ...activity, tokens: activity.tokens + event.input + event.output });
  }
  if (event.type === "tool_end") {
    const finishedStep = activity.steps.findIndex((step) => step.name === event.name && step.outcome === "running");
    const steps = activity.steps.map((step, index) =>
      index === finishedStep ? { ...step, outcome: event.ok ? ("done" as const) : ("refused" as const), resultText: event.result } : step,
    );
    return replaceEntryAt(entries, activityPosition, { ...activity, steps });
  }
  return entries;
}

// Runs once a reply has ended (or was stopped). Adds the cards that belong under it: a bill to approve, a placed
// order, or the restaurants found. Cards are built only from what the server's tools returned, never from the
// model's words, so Genie can't make it look as if an order was placed when it wasn't.
export function finishTurnAndAddCards(entries: ChatEntry[], secondsTaken: number): ChatEntry[] {
  const turnStart = findWhereThisTurnStarts(entries);
  const lastActivityPosition = entries.findLastIndex((entry) => entry.kind === "activity");
  const finishedEntries = entries.map((entry, index): ChatEntry => {
    if (index < turnStart || entry.kind !== "activity") return entry;
    const steps = entry.steps.map((step) => (step.outcome === "running" ? { ...step, outcome: "stopped" as const } : step));
    return { ...entry, steps, isFinished: true, seconds: index === lastActivityPosition ? secondsTaken : 0 };
  });

  const successfulSteps = finishedEntries
    .slice(turnStart)
    .flatMap((entry) => (entry.kind === "activity" ? entry.steps : []))
    .filter((step) => step.outcome === "done");
  const readLastResultOf = <ResultShape>(toolName: string) =>
    readJsonOrNull<ResultShape>(successfulSteps.findLast((step) => step.name === toolName)?.resultText ?? "");

  const order = readLastResultOf<Order>("place_order");
  if (order) return [...finishedEntries, { kind: "placed", order }];
  const preview = readLastResultOf<OrderPreview>("preview_order");
  if (preview) return [...finishedEntries, { kind: "bill", preview }];
  const search = readLastResultOf<SearchResponse>("search_restaurants");
  if (search?.count) {
    // Searches saved before best picks existed don't have them.
    return [...finishedEntries, { kind: "matches", bestPicks: search.best_picks ?? [], restaurants: search.results }];
  }
  return finishedEntries;
}

// Draws a saved chat by playing its events again, so it looks the same as when it was live.
export function rebuildChatFromSavedEvents(savedEvents: SavedChatEvent[]): ChatEntry[] {
  let entries: ChatEntry[] = [];
  for (const event of savedEvents) {
    if (event.type === "user") entries = [...finishTurnAndAddCards(entries, 0), { kind: "user", text: event.text }];
    else entries = addGenieEventToChat(entries, event);
  }
  return finishTurnAndAddCards(entries, 0);
}

const listDishesAndTotal = (cart: Cart) =>
  JSON.stringify([cart.restaurant_id, cart.total, cart.items.map((line) => `${line.dish_id}x${line.quantity}`).sort()]);

// The server checks all of this again when the order is placed. Here it only decides which button to show.
export function workOutBillState(entries: ChatEntry[], billPosition: number, cart: Cart | null, now: number): BillState {
  const { preview } = entries[billPosition] as Extract<ChatEntry, { kind: "bill" }>;
  const laterEntries = entries.slice(billPosition + 1);
  if (laterEntries.some((entry) => entry.kind === "placed")) return "ordered";
  if (laterEntries.some((entry) => entry.kind === "bill")) return "replaced";
  if (cart && listDishesAndTotal(cart) !== listDishesAndTotal(preview.cart)) return "cart_changed";
  if (new Date(preview.expires_at).getTime() <= now) return "expired";
  const userAnsweredOnce = laterEntries.some((entry) => entry.kind === "user");
  return preview.needs_second_confirmation && userAnsweredOnce ? "needs_second_yes" : "ready";
}
