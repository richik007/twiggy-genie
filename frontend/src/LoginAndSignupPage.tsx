import { useState, type FormEvent } from "react";
import { callApi, saveLoginToken } from "./api";
import { ProfileFields, readFieldsFromForm } from "./ProfileFields";
import { Thali } from "./Thali";
import type { UserProfile } from "./types";

const EVERYTHING_GENIE_KEEPS_IN_MIND = [
  { label: "One request" },
  { label: "Something spicy" },
  { label: "Vegetarian" },
  { label: "No peanuts" },
  { label: "Under ₹300" },
  { label: "Here in 30 minutes" },
];

export function LoginAndSignupPage({ onLoggedIn }: { onLoggedIn: (user: UserProfile) => void }) {
  const [isSigningUp, setIsSigningUp] = useState(true);
  const [problem, setProblem] = useState("");
  const [isWaiting, setIsWaiting] = useState(false);

  async function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProblem("");
    setIsWaiting(true);
    try {
      const path = `/api/auth/${isSigningUp ? "signup" : "login"}`;
      const body = readFieldsFromForm(event.currentTarget);
      const { token, user } = await callApi<{ token: string; user: UserProfile }>(path, { method: "POST", body });
      saveLoginToken(token);
      onLoggedIn(user);
    } catch (error) {
      setProblem((error as Error).message);
      setIsWaiting(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-promise">
        <h1>Twiggy Genie</h1>
        <p>Say what you feel like eating. Genie finds the dish, keeps to your rules, and orders only after you say yes.</p>
        <Thali bowls={EVERYTHING_GENIE_KEEPS_IN_MIND} />
      </section>
      <form onSubmit={submitForm}>
        <h2>{isSigningUp ? "Create your account" : "Log in"}</h2>
        {isSigningUp && <label>Name<input name="name" autoComplete="name" /></label>}
        <label>Email<input name="email" type="email" required autoComplete="email" /></label>
        <label>
          {isSigningUp ? "Password, 8 characters or more" : "Password"}
          <input name="password" type="password" minLength={isSigningUp ? 8 : 1} required
            autoComplete={isSigningUp ? "new-password" : "current-password"} />
        </label>
        {isSigningUp && <ProfileFields />}
        {problem && <p role="alert" className="problem">{problem}</p>}
        <button className="main-button" disabled={isWaiting}>{isSigningUp ? "Create account" : "Log in"}</button>
        <button type="button" className="text-button" onClick={() => { setIsSigningUp(!isSigningUp); setProblem(""); }}>
          {isSigningUp ? "I already have an account" : "Create a new account"}
        </button>
      </form>
    </main>
  );
}
