import { useEffect, useState } from "react";
import { callApi, forgetLoginToken, readSavedLoginToken, ServerProblem } from "./api";
import { LoginAndSignupPage } from "./LoginAndSignupPage";
import { OrderingPage } from "./OrderingPage";
import type { UserProfile } from "./types";
import { nameOfOpenChatInBrowser } from "./useGenieChat";

export function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [startupState, setStartupState] = useState<"checking" | "server_down" | "ready">("checking");

  async function checkSavedLogin() {
    setStartupState("checking");
    try {
      if (readSavedLoginToken()) setUser(await callApi<UserProfile>("/api/me"));
    } catch (error) {
      const loginHasExpired = error instanceof ServerProblem && error.httpStatus === 401;
      if (!loginHasExpired) return setStartupState("server_down"); // keep the token: the login may still be fine
      forgetLoginToken();
    }
    setStartupState("ready");
  }
  useEffect(() => {
    checkSavedLogin();
  }, []);

  function forgetUserOnThisComputer() {
    if (user) sessionStorage.removeItem(nameOfOpenChatInBrowser(user.id));
    forgetLoginToken();
    setUser(null);
  }
  async function logOut() {
    await callApi("/api/auth/logout", { method: "POST" }).catch(() => {}); // logged out here even if the server is down
    forgetUserOnThisComputer();
  }

  if (startupState === "checking") return <p className="page-message">Opening Twiggy</p>;
  if (startupState === "server_down") {
    return (
      <div className="page-message">
        <p>Twiggy's server is not answering. Your account is safe.</p>
        <button className="main-button" onClick={checkSavedLogin}>Try again</button>
      </div>
    );
  }
  if (!user) return <LoginAndSignupPage onLoggedIn={setUser} />;
  return (
    <OrderingPage key={user.id} user={user} onUserChanged={setUser} onLogOut={logOut} onLoginExpired={forgetUserOnThisComputer} />
  );
}
