// The JSON the Python server sends, copied from backend/app/schemas.py. If a field is misspelled anywhere
// in the web app, "npm run build" stops with an error instead of the page breaking in front of a user.

export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export type UserProfile = {
  id: number;
  email: string;
  name: string;
  address: string;
  city: string;
  diet: Diet;
  allergens: string[];
  default_budget: number;
};

export type DishSummary = {
  dish_id: string;
  name: string;
  price: number;
  diet_type: string;
  spice_level: number;
  allergens: string[];
  eta_min: number;
  rating: number;
};

export type RestaurantInSearch = {
  restaurant_id: string;
  name: string;
  cuisines: string[];
  rating: number;
  distance_km: number;
  eta_min: number;
  top_dishes: DishSummary[];
};

export type BestPick = {
  dish_id: string;
  name: string;
  diet_type: string;
  restaurant_name: string;
  total_for_one: number;
  why: string[];
};

export type SearchResponse = {
  count: number;
  allergens_avoided: string[];
  best_picks: BestPick[];
  results: RestaurantInSearch[];
  words_without_a_match: string[];
  hidden_because_unsafe: number;
  why_hidden: string[];
  closest_if_nothing_fits: { limit: string; closest: string; name: string; restaurant_name: string }[];
};

export type CartLine = {
  dish_id: string;
  name: string;
  quantity: number;
  line_total: number;
  spice_level: number;
  diet_type: string;
  allergens: string[];
  safe_for_you: boolean;
  blocked_reasons: string[];
};

export type Cart = {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartLine[];
  item_count: number;
  subtotal: number;
  delivery_fee: number;
  gst: number;
  total: number;
  eta_min: number | null;
  budget: number;
  over_budget: boolean;
  issues: string[];
};

export type OrderPreview = {
  confirmation_id: string;
  expires_at: string;
  cart: Cart;
  delivery_address: string;
  needs_second_confirmation: boolean;
  second_confirmation_reasons: string[];
};

export type OrderStatus = "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";

export type Order = {
  order_id: number;
  status: OrderStatus;
  restaurant_id: string;
  restaurant_name: string;
  items: { dish_id: string; name: string; quantity: number }[];
  total: number;
  delivery_address: string;
  placed_at: string;
  estimated_delivery_at: string;
  next_status: OrderStatus | null;
  can_cancel: boolean;
  timeline: { status: OrderStatus; at: string }[];
};

// What POST /api/genie/chat streams, one small event at a time (see stream_genie_reply in genie_agent.py).
export type GenieEvent =
  | { type: "token"; text: string }
  | { type: "tool_start"; name: string; args: string }
  | { type: "tool_end"; name: string; ok: boolean; result: string }
  | { type: "usage"; input: number; output: number }
  | { type: "error"; text: string }
  | { type: "done" };

// A saved chat comes back as the same events, with the user's own messages in between.
export type SavedChatEvent = GenieEvent | { type: "user"; text: string };

export type ChatInList = { chat_id: string; title: string; updated_at: string };
