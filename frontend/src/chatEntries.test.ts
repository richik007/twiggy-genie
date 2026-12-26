import { describe, expect, it } from "vitest";
import { addGenieEventToChat, finishTurnAndAddCards, rebuildChatFromSavedEvents, workOutBillState, type ChatEntry } from "./chatEntries";
import { describeWhatCameOfIt, describeWhatGenieIsDoing } from "./describeToolStep";
import type { Cart, GenieEvent, OrderPreview } from "./types";

const NOW = Date.parse("2026-12-21T13:00:00Z");
const cartWithOneDosa = {
  restaurant_id: "R001",
  total: 380,
  item_count: 1,
  items: [{ dish_id: "D0001", quantity: 1 }],
} as Cart;
const preview = {
  confirmation_id: "cnf_1",
  expires_at: "2026-12-21T13:10:00Z",
  cart: cartWithOneDosa,
  needs_second_confirmation: false,
} as OrderPreview;
const userSays = (text: string): ChatEntry => ({ kind: "user", text });
const bill: ChatEntry = { kind: "bill", preview };

const replay = (events: GenieEvent[], startingEntries: ChatEntry[] = [userSays("dosa please")]) =>
  finishTurnAndAddCards(events.reduce(addGenieEventToChat, startingEntries), 2);
const callTool = (name: string, result: unknown, ok = true): GenieEvent[] => [
  { type: "tool_start", name, args: "{}" },
  { type: "tool_end", name, ok, result: typeof result === "string" ? result : JSON.stringify(result) },
];

describe("building the chat from Genie's events", () => {
  it("joins streamed words into one reply, even when an order update arrives in the middle", () => {
    const firstHalf = addGenieEventToChat([userSays("hi")], { type: "token", text: "Your dosa " });
    const withUpdate: ChatEntry[] = [...firstHalf, { kind: "status", text: "Order 1: Accepted" }];
    const entries = addGenieEventToChat(withUpdate, { type: "token", text: "is coming" });
    expect(entries.filter((entry) => entry.kind === "genie")).toEqual([{ kind: "genie", text: "Your dosa is coming" }]);
  });

  it("matches each result to its own call when the same tool runs twice", () => {
    const [, activity] = replay([...callTool("view_cart", "first"), ...callTool("view_cart", "second")]);
    expect(activity.kind === "activity" && activity.steps.map((step) => step.resultText)).toEqual(["first", "second"]);
  });

  it("shows the bill after the reply", () => {
    const entries = replay([...callTool("preview_order", preview), { type: "token", text: "Shall I order?" }]);
    expect(entries.map((entry) => entry.kind)).toEqual(["user", "activity", "genie", "bill"]);
  });

  it("never shows 'placed' because of what Genie says, or when the server refused", () => {
    const refusal = 'Error executing tool place_order: {"code": "confirmation_expired", "message": "Expired"}';
    const entries = replay([...callTool("place_order", refusal, false), { type: "token", text: "Your order is placed!" }]);
    expect(entries.some((entry) => entry.kind === "placed")).toBe(false);
  });

  it("marks a tool as stopped when the reply is cut off", () => {
    const [, activity] = replay([{ type: "tool_start", name: "get_menu", args: "{}" }]);
    expect(activity.kind === "activity" && activity.steps[0].outcome).toBe("stopped");
  });

  it("does not add this turn's tokens to an older turn", () => {
    const firstTurn = replay(callTool("view_cart", "{}"));
    const secondTurn = replay([{ type: "usage", input: 10, output: 5 }], [...firstTurn, userSays("thanks")]);
    expect(secondTurn[1]).toEqual(firstTurn[1]);
  });
});

describe("reopening a saved chat", () => {
  it("puts the cards back under the right messages, and closes the bill that was ordered", () => {
    const entries = rebuildChatFromSavedEvents([
      { type: "user", text: "dosa" },
      ...callTool("preview_order", preview),
      { type: "token", text: "Shall I?" },
      { type: "user", text: "yes" },
      ...callTool("place_order", { order_id: 7 }),
      { type: "token", text: "Placed." },
    ]);
    const kinds = entries.map((entry) => entry.kind);
    expect(kinds).toEqual(["user", "activity", "genie", "bill", "user", "activity", "genie", "placed"]);
    expect(workOutBillState(entries, 3, null, NOW)).toBe("ordered");
  });

  it("shows a reply that was cut off as stopped", () => {
    const [, activity] = rebuildChatFromSavedEvents([{ type: "user", text: "dosa" }, { type: "tool_start", name: "get_menu", args: "{}" }]);
    expect(activity.kind === "activity" && activity.steps[0].outcome).toBe("stopped");
  });
});

describe("which button a bill shows", () => {
  const stateOf = (entries: ChatEntry[], cart: Cart | null = cartWithOneDosa, now = NOW) => workOutBillState(entries, 0, cart, now);

  it("can be approved while it is fresh and matches the cart", () => expect(stateOf([bill])).toBe("ready"));
  it("closes when it expires", () => expect(stateOf([bill], cartWithOneDosa, NOW + 11 * 60_000)).toBe("expired"));
  it("closes when a quantity changes", () => {
    const twoDosas = { ...cartWithOneDosa, items: [{ dish_id: "D0001", quantity: 2 }] } as Cart;
    expect(stateOf([bill], twoDosas)).toBe("cart_changed");
  });
  it("closes when a newer bill exists", () => expect(stateOf([bill, bill])).toBe("replaced"));
  it("stays closed after ordering, even though the cart is empty by then", () => {
    const placed = { kind: "placed", order: {} } as ChatEntry;
    expect(stateOf([bill, userSays("yes"), placed], { ...cartWithOneDosa, items: [], total: 0 })).toBe("ordered");
  });
  it("asks twice only when the server asked for a second yes", () => {
    const expensiveBill: ChatEntry = { kind: "bill", preview: { ...preview, needs_second_confirmation: true } };
    expect(stateOf([expensiveBill])).toBe("ready");
    expect(stateOf([expensiveBill, userSays("yes")])).toBe("needs_second_yes");
    expect(stateOf([bill, userSays("is it spicy?")])).toBe("ready");
  });
});

describe("explaining tool calls in plain words", () => {
  const step = (name: string, args: object, outcome: "done" | "refused" = "done", resultText = "{}") => ({ name, args, outcome, resultText });

  it("reads search filters back, ignoring the empty ones", () => {
    const args = { query: "paneer", min_spice: 3, max_spice: null, max_total: 300, max_eta_min: 40, avoid_allergens: ["peanut"] };
    expect(describeWhatGenieIsDoing(step("search_restaurants", args))).toBe(
      "Looking for spicy paneer, ₹300 or less in total, here within 40 min, without peanuts",
    );
    expect(describeWhatGenieIsDoing(step("search_restaurants", { max_spice: null }))).toBe("Looking for food");
  });
  it("says what a search could not find, and why", () => {
    const search = (result: object) => describeWhatCameOfIt(step("search_restaurants", {}, "done", JSON.stringify(result)));
    expect(search({ count: 2, words_without_a_match: ["biryani"] })).toBe("No biryani near you. 2 restaurants fit.");
    expect(search({ count: 0, hidden_because_unsafe: 23, why_hidden: ["contains shellfish"] })).toBe(
      "Nothing fits. Left out for your safety: 23 dishes (contains shellfish).",
    );
    const closest = [{ limit: "max_eta_min", closest: "41", name: "Masala Dosa", restaurant_name: "Chaat Hub 1" }];
    expect(search({ count: 0, closest_if_nothing_fits: closest })).toBe("Nothing fits. Closest: Masala Dosa from Chaat Hub 1.");
  });
  it("shows a safety refusal in the server's words", () => {
    const refusal = 'Error executing tool add_to_cart: {"code": "blocked_by_guardrail", "message": "Can\'t add Chaat: contains peanut."}';
    expect(describeWhatCameOfIt(step("add_to_cart", {}, "refused", refusal))).toBe("Can't add Chaat: contains peanut.");
  });
});
