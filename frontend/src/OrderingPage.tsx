// The page after login. It holds what the chat and the side panel share: the cart, the live order and past orders.

import { useEffect, useRef, useState, type FormEvent } from "react";
import { callApi, ServerProblem, streamEvents } from "./api";
import { CartPanel } from "./CartPanel";
import { ChatListPopup } from "./ChatListPopup";
import { ChatWithGenie } from "./ChatWithGenie";
import { ConnectAssistantPopup } from "./ConnectAssistantPopup";
import { FRIENDLY_STATUS_NAMES, makeErrorPlain, showRupees } from "./friendlyWords";
import { LiveOrderPanel, PastOrders } from "./OrderPanels";
import { ProfileFields, readFieldsFromForm } from "./ProfileFields";
import { Popup } from "./smallParts";
import type { Cart, Order, UserProfile } from "./types";
import { useGenieChat } from "./useGenieChat";
import { speakAloud } from "./useVoice";

const PAST_ORDERS_SHOWN = 5;
const MILLISECONDS_BEFORE_RECONNECTING = 4000;
const MILLISECONDS_A_NOTICE_STAYS = 8000;
const SERVER_UNREACHABLE = "Twiggy's server can't be reached. Trying again.";

type Notice = { text: string; buttonText?: string; onButton?: () => void };
type DishToAdd = { dish_id: string; quantity: number };

type OrderingPageProps = {
  user: UserProfile;
  onUserChanged: (user: UserProfile) => void;
  onLogOut: () => void;
  onLoginExpired: () => void;
};

export function OrderingPage({ user, onUserChanged, onLogOut, onLoginExpired }: OrderingPageProps) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [liveOrder, setLiveOrder] = useState<Order | null>(null);
  const [pastOrders, setPastOrders] = useState<Order[]>([]);
  const [openPopup, setOpenPopup] = useState<"profile" | "connect" | "chats" | null>(null);
  const [isCartOpenOnPhone, setIsCartOpenOnPhone] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [profileProblem, setProfileProblem] = useState("");
  const [shouldSpeakReplies, setShouldSpeakReplies] = useState(false);
  const orderBeingWatched = useRef<number | null>(null);
  const waitingToRefresh = useRef<ReturnType<typeof setTimeout>>(undefined);
  const pageIsOpen = useRef(new AbortController()); // aborted on logout, which ends every open request

  const chat = useGenieChat({
    userId: user.id,
    onCartOrOrderChanged: refreshCartAndOrders,
    onLoginExpired,
    onReplyFinished: (replyText) => shouldSpeakReplies && replyText && speakAloud(replyText),
    onProblem: showProblem,
  });

  function showProblem(error: unknown) {
    if (error instanceof ServerProblem && error.httpStatus === 401) return onLoginExpired();
    const isFromServer = error instanceof ServerProblem;
    setNotice({ text: isFromServer ? makeErrorPlain(error.errorCode, error.message) : SERVER_UNREACHABLE });
  }

  function refreshAgainInAMoment() {
    clearTimeout(waitingToRefresh.current); // one waiting refresh is enough
    waitingToRefresh.current = setTimeout(refreshCartAndOrders, MILLISECONDS_BEFORE_RECONNECTING);
  }

  async function refreshCartAndOrders() {
    const signal = pageIsOpen.current.signal;
    try {
      const [newCart, { orders }] = await Promise.all([
        callApi<Cart>("/api/cart", { signal }),
        callApi<{ orders: Order[] }>(`/api/orders?limit=${PAST_ORDERS_SHOWN}`, { signal }),
      ]);
      setCart(newCart);
      setPastOrders(orders);
      setNotice((previous) => (previous?.text === SERVER_UNREACHABLE ? null : previous)); // it is reachable again
      if (orders[0]?.next_status) watchOrderUntilItArrives(orders[0].order_id); // finished orders have no next status
    } catch (error) {
      if (signal.aborted) return;
      const serverIsDown = !(error instanceof ServerProblem) || error.httpStatus >= 500;
      showProblem(error);
      if (serverIsDown) refreshAgainInAMoment();
    }
  }

  async function watchOrderUntilItArrives(orderId: number) {
    if (orderBeingWatched.current === orderId) return;
    orderBeingWatched.current = orderId;
    const signal = pageIsOpen.current.signal;
    let hasArrivedOrBeenCancelled = false;
    try {
      await streamEvents<Order>(`/api/genie/orders/${orderId}/live`, { signal }, (order) => {
        if (orderBeingWatched.current !== orderId) return; // a newer order took over the panel
        hasArrivedOrBeenCancelled = !order.next_status;
        setLiveOrder(order);
        if (order.status !== "PLACED") chat.addStatus(`Order ${orderId}: ${FRIENDLY_STATUS_NAMES[order.status]}`);
      });
    } catch {
      // The connection dropped. The lines below open it again.
    }
    if (signal.aborted || orderBeingWatched.current !== orderId) return;
    orderBeingWatched.current = null;
    if (hasArrivedOrBeenCancelled) refreshCartAndOrders(); // the order now belongs in "Order again"
    else refreshAgainInAMoment();
  }

  useEffect(() => {
    pageIsOpen.current = new AbortController();
    refreshCartAndOrders();
    return () => {
      clearTimeout(waitingToRefresh.current);
      pageIsOpen.current.abort();
    };
  }, []);

  useEffect(() => {
    if (!notice || notice.buttonText || notice.text === SERVER_UNREACHABLE) return; // these wait for something to happen
    const timer = setTimeout(() => setNotice(null), MILLISECONDS_A_NOTICE_STAYS);
    return () => clearTimeout(timer);
  }, [notice]);

  async function addDishes(dishes: DishToAdd[], shouldReplaceCart = false) {
    setNotice(null);
    try {
      for (const [position, dish] of dishes.entries()) {
        const body = { dish_id: dish.dish_id, quantity: dish.quantity, replace_cart: shouldReplaceCart && position === 0 };
        setCart(await callApi<Cart>("/api/cart/items", { method: "POST", body }));
      }
      setNotice({ text: "Added to your cart." });
    } catch (error) {
      if (!(error instanceof ServerProblem) || error.errorCode !== "cart_has_other_restaurant") return showProblem(error);
      setNotice({
        text: `Your cart already has food from ${cart?.restaurant_name}. One order comes from one restaurant.`,
        buttonText: "Empty it and add this",
        onButton: () => addDishes(dishes, true),
      });
    }
  }

  const changeQuantity = (dishId: string, quantity: number) =>
    callApi<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: "PATCH", body: { quantity } }).then(setCart).catch(showProblem);

  const emptyCart = () => callApi<Cart>("/api/cart", { method: "DELETE" }).then(setCart).catch(showProblem);

  const cancelOrder = () =>
    callApi<Order>(`/api/orders/${liveOrder!.order_id}/cancel`, { method: "POST" }).then(setLiveOrder).catch(showProblem);

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProfileProblem("");
    try {
      const body = readFieldsFromForm(event.currentTarget);
      onUserChanged(await callApi<UserProfile>("/api/me/profile", { method: "PUT", body }));
      setOpenPopup(null);
      refreshCartAndOrders(); // a new allergy can make a dish in the cart unsafe
    } catch (error) {
      setProfileProblem((error as Error).message);
    }
  }

  function askForBill() {
    setIsCartOpenOnPhone(false);
    chat.sendMessage("Show me the final bill for my cart");
  }

  return (
    <div className="ordering-page">
      <header className="top-bar">
        <h1>Twiggy Genie</h1>
        <nav>
          {chat.entries.some((entry) => entry.kind === "user") && <button className="text-button" disabled={chat.isGenieBusy} onClick={chat.startNewChat}>New chat</button>}
          <button className="text-button" disabled={chat.isGenieBusy} onClick={() => setOpenPopup("chats")}>Chats</button>
          <button className="text-button" onClick={() => setOpenPopup("connect")}>Connect</button>
          <button className="text-button" onClick={() => setOpenPopup("profile")}>Profile</button>
          <button className="text-button" onClick={onLogOut}>Log out</button>
        </nav>
      </header>

      {notice && (
        <div className="notice" role="status">
          <p>{notice.text}</p>
          {notice.buttonText && <button onClick={notice.onButton}>{notice.buttonText}</button>}
          <button onClick={() => setNotice(null)}>Close</button>
        </div>
      )}

      <ChatWithGenie user={user} entries={chat.entries} isGenieBusy={chat.isGenieBusy} cart={cart} pastOrders={pastOrders}
        shouldSpeakReplies={shouldSpeakReplies} onShouldSpeakRepliesChanged={setShouldSpeakReplies}
        onSend={chat.sendMessage} onStop={chat.stopReply} onEditProfile={() => setOpenPopup("profile")}
        onAddDish={(dishId) => addDishes([{ dish_id: dishId, quantity: 1 }])} />

      <button className="open-cart-on-phone" onClick={() => setIsCartOpenOnPhone(true)}>
        {cart?.item_count ? `Cart: ${cart.item_count} for ${showRupees(cart.total)}` : "Cart and orders"}
      </button>
      <aside className={isCartOpenOnPhone ? "open" : ""}>
        <button className="close-cart-on-phone" onClick={() => setIsCartOpenOnPhone(false)}>Back to the chat</button>
        {liveOrder && <LiveOrderPanel order={liveOrder} onCancel={cancelOrder} />}
        <CartPanel cart={cart} isGenieBusy={chat.isGenieBusy} onChangeQuantity={changeQuantity} onEmptyCart={emptyCart} onAskForBill={askForBill} />
        <PastOrders orders={pastOrders.filter((order) => !order.next_status)} onOrderAgain={(order) => addDishes(order.items)} />
      </aside>

      {openPopup === "chats" && (
        <ChatListPopup openChatId={chat.chatId} onOpenChatDeleted={chat.startNewChat} onProblem={showProblem} onClose={() => setOpenPopup(null)}
          onOpen={(chatId) => { setOpenPopup(null); chat.openChat(chatId); }} />
      )}
      {openPopup === "connect" && <ConnectAssistantPopup onClose={() => setOpenPopup(null)} />}
      {openPopup === "profile" && (
        <Popup title="Your food rules" onClose={() => setOpenPopup(null)}>
          <form onSubmit={saveProfile}>
            <ProfileFields profile={user} />
            {profileProblem && <p role="alert" className="problem">{profileProblem}</p>}
            <button className="main-button">Save</button>
          </form>
        </Popup>
      )}
    </div>
  );
}
