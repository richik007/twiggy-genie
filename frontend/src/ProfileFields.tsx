// The food rules a user sets once. Used on the signup page and in the profile popup.

import { FRIENDLY_ALLERGEN_NAMES, FRIENDLY_DIET_NAMES, showCity } from "./friendlyWords";
import { DietMark } from "./smallParts";
import type { Diet, UserProfile } from "./types";

const CITIES_TWIGGY_DELIVERS_IN = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIET_MARK_FOR_EACH_DIET: Record<Diet, string> = { veg: "veg", jain: "veg", eggetarian: "egg", nonveg: "nonveg" };

export function ProfileFields({ profile }: { profile?: UserProfile }) {
  const savedAllergens = profile?.allergens ?? [];
  const allergensWithoutACheckbox = savedAllergens.filter((allergen) => !(allergen in FRIENDLY_ALLERGEN_NAMES));
  return (
    <>
      <fieldset>
        <legend>What do you eat?</legend>
        <div className="choices">
          {(Object.keys(FRIENDLY_DIET_NAMES) as Diet[]).map((diet) => (
            <label key={diet} className="choice">
              <input type="radio" name="diet" value={diet} defaultChecked={diet === (profile?.diet ?? "veg")} />
              <DietMark dietType={DIET_MARK_FOR_EACH_DIET[diet]} />
              {FRIENDLY_DIET_NAMES[diet]}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>What must never be in your food?</legend>
        <div className="choices">
          {Object.entries(FRIENDLY_ALLERGEN_NAMES).map(([allergen, friendlyName]) => (
            <label key={allergen} className="choice allergen">
              <input type="checkbox" name="allergens" value={allergen} defaultChecked={savedAllergens.includes(allergen)} />
              {friendlyName}
            </label>
          ))}
        </div>
        <label>
          Anything else, separated by commas
          <input name="other_allergens" defaultValue={allergensWithoutACheckbox.join(", ").replaceAll("_", " ")} />
        </label>
      </fieldset>
      <div className="fields-side-by-side">
        <label>
          City
          <select name="city" defaultValue={profile?.city ? showCity(profile.city) : "Bengaluru"}>
            {CITIES_TWIGGY_DELIVERS_IN.map((city) => <option key={city}>{city}</option>)}
          </select>
        </label>
        <label>
          Budget for one order, in ₹
          <input name="default_budget" type="number" min={50} max={100000} defaultValue={profile?.default_budget ?? 500} required />
        </label>
      </div>
      <label>
        Delivery address
        <input name="address" defaultValue={profile?.address} autoComplete="street-address" />
      </label>
    </>
  );
}

export function readFieldsFromForm(form: HTMLFormElement): Record<string, unknown> {
  const formData = new FormData(form);
  const { other_allergens, ...fields } = Object.fromEntries(formData);
  if (other_allergens === undefined) return fields; // the login form has no food questions
  const typedAllergens = String(other_allergens).split(",").map((word) => word.trim()).filter(Boolean);
  return { ...fields, allergens: [...formData.getAll("allergens"), ...typedAllergens] };
}
