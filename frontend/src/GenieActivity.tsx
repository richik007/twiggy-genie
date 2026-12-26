// What Genie did for one message: each tool call as a sentence, with the exact input and output one click away.

import type { ActivityEntry, ToolStep } from "./chatEntries";
import { describeWhatCameOfIt, describeWhatGenieIsDoing } from "./describeToolStep";

export function GenieActivity({ activity }: { activity: ActivityEntry }) {
  const steps = <ol>{activity.steps.map((step, position) => <OneStep key={position} step={step} />)}</ol>;
  if (!activity.isFinished) return <div className="activity">{steps}</div>;

  const howManyRefused = activity.steps.filter((step) => step.outcome === "refused").length;
  const summary = [
    `${activity.steps.length} ${activity.steps.length === 1 ? "step" : "steps"}`,
    activity.seconds > 0 && `${activity.seconds.toFixed(1)} seconds`,
    activity.tokens > 0 && `${activity.tokens.toLocaleString("en-IN")} tokens`,
    howManyRefused > 0 && `${howManyRefused} stopped by a safety rule or error`,
  ].filter(Boolean);
  return (
    <details className="activity">
      <summary>How Genie did this: {summary.join(", ")}</summary>
      {steps}
    </details>
  );
}

function OneStep({ step }: { step: ToolStep }) {
  return (
    <li className={step.outcome}>
      <details>
        <summary>
          <span>{describeWhatGenieIsDoing(step)}</span>
          <span className="step-result">{describeWhatCameOfIt(step)}</span>
        </summary>
        <p>MCP tool <code>{step.name}</code> was sent:</p>
        <pre>{JSON.stringify(step.args, null, 2)}</pre>
        {step.resultText && <><p>It answered:</p><pre>{step.resultText}</pre></>}
      </details>
    </li>
  );
}
