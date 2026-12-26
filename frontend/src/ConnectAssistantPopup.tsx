// Everything needed to order from Claude, Cursor or any other MCP client instead of this page.

import { useState } from "react";
import { readSavedLoginToken } from "./api";
import { Popup } from "./smallParts";

export function ConnectAssistantPopup({ onClose }: { onClose: () => void }) {
  const [whatWasCopied, setWhatWasCopied] = useState("");
  const mcpAddress = `${window.location.origin}/mcp`;
  const token = readSavedLoginToken() ?? "";
  const claudeDesktopSettings = JSON.stringify(
    {
      mcpServers: {
        twiggy: {
          command: "npx",
          args: ["-y", "mcp-remote", mcpAddress, "--header", "Authorization:${TWIGGY_AUTH}"],
          env: { TWIGGY_AUTH: `Bearer ${token}` },
        },
      },
    },
    null,
    2,
  );
  const settingsWithTokenHidden = claudeDesktopSettings.replace(token, `${token.slice(0, 8)}...`);

  async function copy(name: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setWhatWasCopied(`${name} copied.`);
    } catch {
      setWhatWasCopied("This browser blocked copying. Open Twiggy over https or on localhost.");
    }
  }

  return (
    <Popup title="Connect another assistant" onClose={onClose}>
      <p>Any assistant that speaks MCP can order for you, with the same diet, allergy and budget rules.</p>
      <h3>Address</h3>
      <p className="copy-row"><code>{mcpAddress}</code><button onClick={() => copy("Address", mcpAddress)}>Copy address</button></p>
      <h3>Your token</h3>
      <p className="copy-row"><code>{token.slice(0, 8)}...</code><button onClick={() => copy("Token", token)}>Copy token</button></p>
      <p className="warning">Treat the token like a password: whoever has it can order food as you. Logging out here switches it off.</p>
      <h3>Claude Desktop</h3>
      <p>Open Settings, Developer, Edit config, and paste this. It needs Node.js.</p>
      <pre>{settingsWithTokenHidden}</pre>
      <button onClick={() => copy("Claude Desktop settings", claudeDesktopSettings)}>Copy these settings</button>
      <p role="status">{whatWasCopied}</p>
    </Popup>
  );
}
