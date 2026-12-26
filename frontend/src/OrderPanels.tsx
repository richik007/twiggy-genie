// The order on its way, and the ones before it.

import { FRIENDLY_STATUS_NAMES, showClockTime, showRupees } from "./friendlyWords";
import { useCurrentTime } from "./smallParts";
import type { Order, OrderStatus } from "./types";

const STATUSES_OF_A_NORMAL_DELIVERY: OrderStatus[] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const MILLISECONDS_IN_A_MINUTE = 60_000;

export const listDishes = (order: Order) => order.items.map((line) => `${line.quantity} × ${line.name}`).join(", ");

export function LiveOrderPanel({ order, onCancel }: { order: Order; onCancel: () => void }) {
  const now = useCurrentTime(5000);
  const minutesLeft = Math.max(1, Math.ceil((new Date(order.estimated_delivery_at).getTime() - now) / MILLISECONDS_IN_A_MINUTE));
  const isOnItsWay = order.next_status !== null;
  const timeOfEachStatus = new Map(order.timeline.map((step) => [step.status, step.at]));
  const statusesToShow = order.status === "CANCELLED" ? order.timeline.map((step) => step.status) : STATUSES_OF_A_NORMAL_DELIVERY;

  return (
    <section className="live-order" aria-label={`Order ${order.order_id}`}>
      <h2>{isOnItsWay ? `${minutesLeft} min away` : FRIENDLY_STATUS_NAMES[order.status]}</h2>
      <p>Order {order.order_id} from {order.restaurant_name}: {listDishes(order)}</p>
      <ol>
        {statusesToShow.map((status) => (
          <li key={status} className={timeOfEachStatus.has(status) ? "reached" : ""} aria-current={status === order.status ? "step" : undefined}>
            <span>{FRIENDLY_STATUS_NAMES[status]}</span>
            {timeOfEachStatus.has(status) && <time>{showClockTime(timeOfEachStatus.get(status)!)}</time>}
          </li>
        ))}
      </ol>
      {order.can_cancel && <button onClick={onCancel}>Cancel order</button>}
    </section>
  );
}

export function PastOrders({ orders, onOrderAgain }: { orders: Order[]; onOrderAgain: (order: Order) => void }) {
  if (!orders.length) return null;
  return (
    <section className="past-orders">
      <h2>Order again</h2>
      <ul>
        {orders.map((order) => (
          <li key={order.order_id}>
            <div>
              <strong>{order.restaurant_name}</strong>
              <p>{listDishes(order)}</p>
              <p>{new Date(order.placed_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}, {showRupees(order.total)}</p>
            </div>
            <button aria-label={`Put order ${order.order_id} in the cart again`} onClick={() => onOrderAgain(order)}>Add</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
