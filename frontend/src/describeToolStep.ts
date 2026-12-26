// Explains each MCP tool call in one plain sentence: what Genie is doing, and what came of it.

import { joinWithAnd, makeErrorPlain, showAllergen, showRupees } from "./friendlyWords";
import type { ToolStep } from "./chatEntries";
import type { Cart, Order, OrderPreview, SearchResponse } from "./types";

export function readJsonOrNull<ExpectedShape>(text: string): ExpectedShape | null {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function describeSearchFilters(args: Record<string, any>): string {
  const spiceWords = args.min_spice >= 3 ? "spicy" : (args.max_spice ?? 5) <= 2 ? "mild" : "";
  const whatToFind = [spiceWords, args.query || args.cuisine || "food"].filter(Boolean).join(" ");
  const limits = [
    args.max_total && `${showRupees(args.max_total)} or less in total`,
    args.max_price && `dishes up to ${showRupees(args.max_price)}`,
    args.max_eta_min && `here within ${args.max_eta_min} min`,
    args.min_rating && `rated ${args.min_rating} or better`,
    args.avoid_allergens?.length && `without ${joinWithAnd(args.avoid_allergens.map(showAllergen))}`,
  ].filter(Boolean);
  return [`Looking for ${whatToFind}`, ...limits].join(", ");
}

export function describeWhatGenieIsDoing({ name, args }: ToolStep): string {
  switch (name) {
    case "search_restaurants":
      return describeSearchFilters(args);
    case "get_menu":
      return "Reading the menu";
    case "add_to_cart":
      return "Adding to your cart";
    case "update_cart_item":
      return args.quantity === 0 ? "Taking a dish out of your cart" : `Changing the quantity to ${args.quantity}`;
    case "view_cart":
      return "Checking your cart";
    case "preview_order":
      return "Working out the final bill";
    case "place_order":
      return "Placing the order";
    case "track_order":
      return "Checking your order";
    case "cancel_order":
      return "Cancelling the order";
    case "get_user_profile":
      return "Checking your diet, allergies and favourites";
    case "get_order_history":
      return "Looking at your past orders";
    default:
      return name.replaceAll("_", " ");
  }
}

function describeSearchResult(search: SearchResponse): string {
  const missing = search.words_without_a_match?.length ? `No ${joinWithAnd(search.words_without_a_match)} near you. ` : "";
  const hidden = search.hidden_because_unsafe
    ? ` Left out for your safety: ${search.hidden_because_unsafe} ${search.hidden_because_unsafe === 1 ? "dish" : "dishes"} (${search.why_hidden.join("; ")}).`
    : "";
  if (search.count) return `${missing}${search.count} ${search.count === 1 ? "restaurant fits" : "restaurants fit"}.${hidden}`;
  const closest = search.closest_if_nothing_fits?.[0];
  return `${missing}Nothing fits.${closest ? ` Closest: ${closest.name} from ${closest.restaurant_name}.` : ""}${hidden}`;
}

function describeRefusal(resultText: string): string {
  // The server's own refusals look like: Error executing tool add_to_cart: {"code": ..., "message": ...}
  const error = readJsonOrNull<{ code: string; message: string }>(resultText.slice(resultText.indexOf("{")));
  if (error?.message) return makeErrorPlain(error.code, error.message);
  if (resultText.startsWith("Only the user's own yes")) return "Held back: only your own yes places an order.";
  if (resultText.startsWith("This exact call already failed")) return "Skipped: that had already failed.";
  if (resultText.startsWith("You already have this result")) return "Skipped: already looked at that.";
  return "That did not work.";
}

export function describeWhatCameOfIt({ name, outcome, resultText }: ToolStep): string {
  if (outcome === "running") return "";
  if (outcome === "stopped") return "Stopped";
  if (outcome === "refused") return describeRefusal(resultText);
  const result = readJsonOrNull<any>(resultText);
  if (!result) return "Done";
  switch (name) {
    case "search_restaurants":
      return describeSearchResult(result as SearchResponse);
    case "get_menu":
      return `${result.name}, ${result.items.length} dishes`;
    case "add_to_cart":
    case "update_cart_item":
    case "view_cart": {
      const cart = result as Cart;
      return cart.item_count ? `${cart.item_count} in the cart, ${showRupees(cart.total)}` : "The cart is empty";
    }
    case "preview_order":
      return `${showRupees((result as OrderPreview).cart.total)}, waiting for your yes`;
    case "place_order":
    case "track_order":
    case "cancel_order": {
      const order = result as Order;
      return `Order ${order.order_id}: ${order.status.toLowerCase().replaceAll("_", " ")}`;
    }
    case "get_order_history":
      return `${result.count} ${result.count === 1 ? "order" : "orders"}`;
    default:
      return "Done";
  }
}
