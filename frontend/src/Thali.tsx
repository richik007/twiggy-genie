// A steel plate with six bowls. Before login the bowls show what Genie can juggle; in the chat each bowl is a request.

export type Bowl = { label: string; request?: string };

const FOOD_IN_EACH_BOWL = ["rice", "dal", "palak", "beetroot", "rasam", "kheer"];

export function Thali({ bowls, onChoose }: { bowls: Bowl[]; onChoose?: (request: string) => void }) {
  return (
    <div className="thali">
      {bowls.map((bowl, position) => {
        const className = `bowl bowl-${position} ${FOOD_IN_EACH_BOWL[position]}`;
        if (!onChoose || !bowl.request) return <span key={bowl.label} className={className}>{bowl.label}</span>;
        return (
          <button key={bowl.label} className={className} onClick={() => onChoose(bowl.request!)}>{bowl.label}</button>
        );
      })}
    </div>
  );
}
