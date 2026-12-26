// What Genie's last search found: the best picks with the server's reasons, and every restaurant behind one click.
// Adding a dish here goes through the same safety checks as Genie does.

import { joinWithAnd, showAllergen, showRupees } from "./friendlyWords";
import { DietMark, SpiceLevel } from "./smallParts";
import type { BestPick, RestaurantInSearch } from "./types";

const DISHES_SHOWN_PER_RESTAURANT = 2;

type DishMatchesProps = { bestPicks: BestPick[]; restaurants: RestaurantInSearch[]; onAddDish: (dishId: string) => void };

export function DishMatches({ bestPicks, restaurants, onAddDish }: DishMatchesProps) {
  if (bestPicks.length === 0) return <AllRestaurants restaurants={restaurants} onAddDish={onAddDish} />;
  return (
    <>
      <ul className="best-picks" aria-label="Best picks">
        {bestPicks.map((pick) => (
          <li key={pick.dish_id}>
            <DietMark dietType={pick.diet_type} />
            <div>
              <strong>{pick.name}</strong>
              <p>{pick.restaurant_name}</p>
              <p>{capitalizeFirstLetter(pick.why.join(", "))}</p>
            </div>
            <button aria-label={`Add ${pick.name} from ${pick.restaurant_name}`} onClick={() => onAddDish(pick.dish_id)}>Add</button>
          </li>
        ))}
      </ul>
      <details className="all-matches">
        <summary>{restaurants.length === 1 ? "More from this restaurant" : `All ${restaurants.length} restaurants`}</summary>
        <AllRestaurants restaurants={restaurants} onAddDish={onAddDish} />
      </details>
    </>
  );
}

const capitalizeFirstLetter = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function AllRestaurants({ restaurants, onAddDish }: Omit<DishMatchesProps, "bestPicks">) {
  return (
    <section className="matches" aria-label="Restaurants that fit">
      {restaurants.map((restaurant) => (
        <article key={restaurant.restaurant_id}>
          <h3>{restaurant.name}</h3>
          <p>{restaurant.cuisines.join(", ")}, rated {restaurant.rating}, {restaurant.distance_km} km away</p>
          <ul>
            {restaurant.top_dishes.slice(0, DISHES_SHOWN_PER_RESTAURANT).map((dish) => (
              <li key={dish.dish_id}>
                <DietMark dietType={dish.diet_type} />
                <div>
                  <strong>{dish.name}</strong>
                  <p>{showRupees(dish.price)}, about {dish.eta_min} min <SpiceLevel level={dish.spice_level} /></p>
                  {dish.allergens.length > 0 && <p>Has {joinWithAnd(dish.allergens.map(showAllergen))}</p>}
                </div>
                <button aria-label={`Add ${dish.name} from ${restaurant.name}`} onClick={() => onAddDish(dish.dish_id)}>Add</button>
              </li>
            ))}
          </ul>
        </article>
      ))}
    </section>
  );
}
