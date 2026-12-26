// The conversation with Genie: sending a message, reading the streamed reply, stopping it, starting over.

import { useEffect, useRef, useState } from "react";
import { callApi, ServerProblem, streamEvents } from "./api";
import { addGenieEventToChat, finishTurnAndAddCards, rebuildChatFromSavedEvents, type ChatEntry } from "./chatEntries";
import type { GenieEvent, SavedChatEvent } from "./types";

const TOOLS_THAT_CHANGE_CART_OR_ORDER = ["add_to_cart", "update_cart_item", "place_order", "cancel_order"];

const makeChatId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

// The server saves the chats. This tab only remembers which one was open, so a page reload brings it back.
export const nameOfOpenChatInBrowser = (userId: number) => `twiggy_open_chat_${userId}`;

type ChatSettings = {
  userId: number;
  onCartOrOrderChanged: () => void;
  onLoginExpired: () => void;
  onReplyFinished: (replyText: string) => void;
  onProblem: (error: unknown) => void;
};

export function useGenieChat({ userId, onCartOrOrderChanged, onLoginExpired, onReplyFinished, onProblem }: ChatSettings) {
  const [chatId, setChatId] = useState(() => sessionStorage.getItem(nameOfOpenChatInBrowser(userId)) ?? makeChatId());
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [isGenieBusy, setIsGenieBusy] = useState(false);
  const stopButton = useRef<AbortController | null>(null);

  useEffect(() => sessionStorage.setItem(nameOfOpenChatInBrowser(userId), chatId), [chatId, userId]);

  async function openChat(chatIdToOpen: string) {
    try {
      const savedEvents = await callApi<SavedChatEvent[]>(`/api/genie/chats/${encodeURIComponent(chatIdToOpen)}`);
      setChatId(chatIdToOpen);
      setEntries((previous) => {
        const userWroteWhileItLoaded = chatIdToOpen === chatId && previous.some((entry) => entry.kind === "user");
        return userWroteWhileItLoaded ? previous : rebuildChatFromSavedEvents(savedEvents);
      });
    } catch (error) {
      onProblem(error);
    }
  }
  useEffect(() => {
    openChat(chatId); // a brand-new chat simply comes back empty
  }, []);

  useEffect(() => () => stopButton.current?.abort(), []); // logging out stops a reply that is still coming in

  // A microphone can mishear, so the server is told when a message was spoken: a spoken "yes" orders nothing.
  async function sendMessage(message: string, wasSpoken = false) {
    if (!message.trim() || isGenieBusy) return;
    setEntries((previous) => [...previous, { kind: "user", text: message.trim() }]);
    setIsGenieBusy(true);
    const startedAt = Date.now();
    const thisReply = new AbortController();
    stopButton.current = thisReply;
    let replyText = "";
    try {
      const request = { method: "POST", body: { chat_id: chatId, message: message.trim(), spoken: wasSpoken }, signal: thisReply.signal };
      await streamEvents<GenieEvent>("/api/genie/chat", request, (event) => {
        if (event.type === "token") replyText += event.text;
        if (event.type === "tool_end" && TOOLS_THAT_CHANGE_CART_OR_ORDER.includes(event.name)) onCartOrOrderChanged();
        setEntries((previous) => addGenieEventToChat(previous, event));
      });
      onReplyFinished(replyText);
    } catch (error) {
      if (error instanceof ServerProblem && error.httpStatus === 401) return onLoginExpired();
      if (!thisReply.signal.aborted) {
        const text = error instanceof ServerProblem ? error.message : "The connection to Twiggy dropped.";
        setEntries((previous) => addGenieEventToChat(previous, { type: "error", text }));
      }
      onCartOrOrderChanged(); // a tool may have finished on the server just before the stream broke
    } finally {
      setEntries((previous) => finishTurnAndAddCards(previous, (Date.now() - startedAt) / 1000));
      setIsGenieBusy(false);
    }
  }

  return {
    entries,
    isGenieBusy,
    sendMessage,
    stopReply: () => stopButton.current?.abort(),
    chatId,
    openChat,
    startNewChat: () => {
      setChatId(makeChatId());
      setEntries([]);
    },
    addStatus: (text: string) =>
      setEntries((previous) =>
        previous.some((entry) => entry.kind === "status" && entry.text === text) ? previous : [...previous, { kind: "status", text }],
      ),
  };
}
