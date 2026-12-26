// Turns the server's codes and numbers into words a hungry person understands.

import type { Diet, OrderStatus, UserProfile } from "./types";

export const FRIENDLY_DIET_NAMES: Record<Diet, string> = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-vegetarian",
};

export const FRIENDLY_STATUS_NAMES: Record<OrderStatus, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted by the restaurant",
  PREPARING: "Being cooked",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

// The names on the left are the ones backend/app/guardrails.py uses.
export const FRIENDLY_ALLERGEN_NAMES: Record<string, string> = {
  peanut: "peanuts",
  tree_nut: "tree nuts",
  dairy: "dairy",
  gluten: "gluten",
  soy: "soy",
  egg: "egg",
  fish: "fish",
  shellfish: "shellfish",
  sesame: "sesame",
  mustard: "mustard",
};

// Some server messages are written for an AI ("Send replace_cart=true..."). People see these instead.
const PLAIN_MESSAGES_FOR_ERROR_CODES: Record<string, string> = {
  cart_has_other_restaurant: "Your cart already has food from another restaurant.",
  second_confirmation_required: "This amount needs a second yes from you.",
  confirmation_expired: "That bill has expired. A fresh one is needed.",
  confirmation_not_found: "There was no valid bill to order from.",
  cart_changed_since_preview: "The cart or address changed after the bill was made. A fresh one is needed.",
};

export const makeErrorPlain = (errorCode: string, serverMessage: string) =>
  PLAIN_MESSAGES_FOR_ERROR_CODES[errorCode] || serverMessage;

export const showRupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;

export const showAllergen = (allergen: string) => FRIENDLY_ALLERGEN_NAMES[allergen] || allergen.replaceAll("_", " ");

export const showCity = (city: string) => city.replace(/\b\w/g, (firstLetter) => firstLetter.toUpperCase());

export const showClockTime = (isoTime: string) =>
  new Date(isoTime).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

export const joinWithAnd = (words: string[]) =>
  words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;

export function describeProfileInOneLine(user: UserProfile): string {
  const facts = [FRIENDLY_DIET_NAMES[user.diet]];
  if (user.allergens.length) facts.push(`no ${joinWithAnd(user.allergens.map(showAllergen))}`);
  facts.push(`up to ${showRupees(user.default_budget)} an order`);
  return `${facts.join(", ")}${user.city ? `, delivered in ${showCity(user.city)}` : ""}.`;
}
