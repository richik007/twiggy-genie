// The user's earlier conversations with Genie, newest first.

import { useEffect, useState } from "react";
import { callApi } from "./api";
import { Popup } from "./smallParts";
import type { ChatInList } from "./types";

type ChatListPopupProps = {
  openChatId: string;
  onOpen: (chatId: string) => void;
  onOpenChatDeleted: () => void;
  onProblem: (error: unknown) => void;
  onClose: () => void;
};

export function ChatListPopup({ openChatId, onOpen, onOpenChatDeleted, onProblem, onClose }: ChatListPopupProps) {
  const [chats, setChats] = useState<ChatInList[] | null>(null);

  const loadChats = () => callApi<ChatInList[]>("/api/genie/chats").then(setChats).catch(onProblem);
  useEffect(() => {
    loadChats();
  }, []);

  async function deleteChat(chatId: string) {
    try {
      await callApi(`/api/genie/chats/${encodeURIComponent(chatId)}`, { method: "DELETE" });
      if (chatId === openChatId) onOpenChatDeleted();
      await loadChats();
    } catch (error) {
      onProblem(error);
    }
  }

  return (
    <Popup title="Your chats" onClose={onClose}>
      {chats?.length === 0 && <p>No chats yet. Tell Genie what you feel like eating.</p>}
      <ul className="chat-list">
        {chats?.map((chat) => (
          <li key={chat.chat_id}>
            <button className="text-button" onClick={() => onOpen(chat.chat_id)}>
              {chat.title}
              <span>
                {new Date(chat.updated_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}
                {chat.chat_id === openChatId && ", open now"}
              </span>
            </button>
            <button aria-label={`Delete the chat ${chat.title}`} onClick={() => deleteChat(chat.chat_id)}>Delete</button>
          </li>
        ))}
      </ul>
    </Popup>
  );
}
