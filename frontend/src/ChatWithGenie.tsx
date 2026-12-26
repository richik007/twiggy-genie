import { useEffect, useRef, useState } from "react";
import { BillToApprove } from "./BillToApprove";
import { workOutBillState, type ChatEntry } from "./chatEntries";
import { DishMatches } from "./DishMatches";
import { describeProfileInOneLine, showClockTime, showRupees } from "./friendlyWords";
import { GenieActivity } from "./GenieActivity";
import { useCurrentTime } from "./smallParts";
import { Thali, type Bowl } from "./Thali";
import type { Cart, Order, UserProfile } from "./types";
import { useVoice, VOICE_LANGUAGES, type VoiceLanguage } from "./useVoice";

const PIXELS_FROM_THE_END_THAT_STILL_COUNT_AS_READING_THE_END = 120;

type ChatWithGenieProps = {
  user: UserProfile;
  entries: ChatEntry[];
  isGenieBusy: boolean;
  cart: Cart | null;
  pastOrders: Order[];
  shouldSpeakReplies: boolean;
  onShouldSpeakRepliesChanged: (shouldSpeak: boolean) => void;
  onSend: (message: string, wasSpoken?: boolean) => void;
  onStop: () => void;
  onAddDish: (dishId: string) => void;
  onEditProfile: () => void;
};

export function ChatWithGenie(props: ChatWithGenieProps) {
  const { user, entries, isGenieBusy, cart, pastOrders, onSend } = props;
  const [typedMessage, setTypedMessage] = useState("");
  const [voiceLanguage, setVoiceLanguage] = useState<VoiceLanguage>("en-IN");
  const [voiceProblem, setVoiceProblem] = useState("");
  const now = useCurrentTime(1000);
  const messageBox = useRef<HTMLInputElement>(null);
  const chatLog = useRef<HTMLDivElement>(null);
  const isReadingTheEnd = useRef(true);

  const voice = useVoice({
    language: voiceLanguage,
    onWordsSoFar: setTypedMessage,
    onFinishedSpeaking: (words) => send(words, true),
    onProblem: setVoiceProblem,
  });

  useEffect(() => {
    // Follow the newest text, unless the user scrolled up to read something.
    if (isReadingTheEnd.current) chatLog.current!.scrollTop = chatLog.current!.scrollHeight;
  }, [entries, isGenieBusy]);
  useEffect(() => {
    // The chat gets shorter when a notice or the phone keyboard appears. Keep the newest text in view then too.
    const watcher = new ResizeObserver(([{ target }]) => {
      if (isReadingTheEnd.current) target.scrollTop = target.scrollHeight;
    });
    watcher.observe(chatLog.current!);
    return () => watcher.disconnect();
  }, []);

  function rememberIfReadingTheEnd() {
    const { scrollHeight, scrollTop, clientHeight } = chatLog.current!;
    isReadingTheEnd.current = scrollHeight - scrollTop - clientHeight < PIXELS_FROM_THE_END_THAT_STILL_COUNT_AS_READING_THE_END;
  }

  function send(message: string, wasSpoken = false) {
    setTypedMessage("");
    setVoiceProblem("");
    isReadingTheEnd.current = true;
    onSend(message, wasSpoken);
  }

  const lastUserMessage = entries.findLastIndex((entry) => entry.kind === "user");

  function showOneEntry(entry: ChatEntry, position: number) {
    switch (entry.kind) {
      case "activity":
        return <GenieActivity key={position} activity={entry} />;
      case "matches":
        return <DishMatches key={position} bestPicks={entry.bestPicks} restaurants={entry.restaurants} onAddDish={props.onAddDish} />;
      case "bill":
        return (
          <BillToApprove key={position} preview={entry.preview} billState={workOutBillState(entries, position, cart, now)} now={now}
            isGenieBusy={isGenieBusy} onSend={send} onWantsChange={() => messageBox.current!.focus()} />
        );
      case "placed":
        return (
          <section key={position} className="placed">
            <h3>Order {entry.order.order_id} is placed</h3>
            <p>
              {entry.order.restaurant_name}, {showRupees(entry.order.total)}. Expected at {showClockTime(entry.order.estimated_delivery_at)}.
            </p>
          </section>
        );
      case "problem":
        return (
          <div key={position} className="problem" role="alert">
            <p>{entry.text}</p>
            {position > lastUserMessage && entry.messageToRetry && (
              <button disabled={isGenieBusy} onClick={() => send(entry.messageToRetry)}>Send it again</button>
            )}
          </div>
        );
      default:
        return <p key={position} className={entry.kind}>{entry.text}</p>;
    }
  }

  const isWaitingForFirstWords = isGenieBusy && entries.at(-1)?.kind === "user";
  return (
    <main className="chat">
      <div className="chat-log" ref={chatLog} onScroll={rememberIfReadingTheEnd} role="log" aria-busy={isGenieBusy}>
        {lastUserMessage === -1 && (
          <div className="welcome">
            <h2>{user.name ? `${user.name}, what are you hungry for?` : "What are you hungry for?"}</h2>
            <p>
              {describeProfileInOneLine(user)} <button className="text-button" onClick={props.onEditProfile}>Change</button>
            </p>
            <Thali bowls={chooseBowlsForThisMoment(new Date().getHours(), pastOrders)} onChoose={send} />
          </div>
        )}
        {entries.map(showOneEntry)}
        {isWaitingForFirstWords && <p className="status working">Genie is thinking</p>}
      </div>

      {voiceProblem && <p role="alert" className="problem">{voiceProblem}</p>}
      <form className="message-form" onSubmit={(event) => { event.preventDefault(); send(typedMessage); }}>
        <input ref={messageBox} aria-label="Message to Genie" value={typedMessage} maxLength={1000}
          placeholder={voice.isListening ? "Listening" : "Spicy paneer under ₹250"}
          onChange={(event) => setTypedMessage(event.target.value)} />
        {voice.canListen && (
          <button type="button" aria-pressed={voice.isListening} disabled={isGenieBusy}
            onClick={voice.isListening ? voice.stopListening : voice.startListening}>
            {voice.isListening ? "Done" : "Speak"}
          </button>
        )}
        {isGenieBusy
          ? <button type="button" className="main-button" onClick={props.onStop}>Stop</button>
          : <button className="main-button" disabled={!typedMessage.trim()}>Send</button>}
      </form>
      <div className="voice-settings">
        <label>
          <input type="checkbox" checked={props.shouldSpeakReplies} onChange={(event) => props.onShouldSpeakRepliesChanged(event.target.checked)} />
          Read aloud
        </label>
        {voice.canListen && (
          <label>
            I speak
            <select value={voiceLanguage} onChange={(event) => setVoiceLanguage(event.target.value as VoiceLanguage)}>
              {Object.entries(VOICE_LANGUAGES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
          </label>
        )}
      </div>
    </main>
  );
}

function chooseBowlsForThisMoment(hour: number, pastOrders: Order[]): Bowl[] {
  const lastDeliveredOrder = pastOrders.find((order) => order.status !== "CANCELLED");
  const usual = lastDeliveredOrder
    ? { label: "My usual", request: "Order my usual" }
    : { label: "Surprise me", request: "Surprise me with a well rated dish that fits my budget" };
  return [
    usual,
    chooseMealForThisHour(hour),
    { label: "Light, not spicy", request: "Something light and not spicy, under ₹250" },
    { label: "Kuch meetha, ₹150 tak", request: "Bhai kuch meetha khila do, 150 ke andar" },
    { label: "Spicy, under ₹300", request: "Something spicy under ₹300 that arrives in 40 minutes" },
    { label: "The fastest food", request: "What can reach me fastest right now?" },
  ];
}

function chooseMealForThisHour(hour: number): Bowl {
  if (hour >= 5 && hour < 11) return { label: "Breakfast", request: "A South Indian breakfast for one" };
  if (hour >= 11 && hour < 16) return { label: "A filling lunch", request: "A filling lunch for one" };
  if (hour >= 16 && hour < 19) return { label: "Evening snack", request: "An evening snack for one" };
  return { label: "Dinner for two", request: "Dinner for two" };
}
