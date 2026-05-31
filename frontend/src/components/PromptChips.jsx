// Quick-start example prompts for the chat composer. Each chip is just a
// message the user "types" — clicking one runs the exact same guided-intake
// flow as typing it by hand, so the chips carry real budget / bedroom /
// distance values for the assistant to parse.

export const PROMPT_CHIPS = [
  '2 bedroom under $2,500 within 3 miles',
  'Studio under $1,800',
  '3 bedrooms under $3,000 within 5 miles',
  '1 bedroom, max $2,000, within 1 mile of campus',
];

export default function PromptChips({ onPick, compact = false }) {
  return (
    <div
      className={`mt-4 flex flex-wrap gap-2 ${compact ? '' : 'sm:mt-5'}`}
    >
      {PROMPT_CHIPS.map((text) => (
        <button
          key={text}
          type="button"
          onClick={() => onPick(text)}
          className="group rounded-chip bg-white border border-ink-100 px-3.5 py-1.5 text-sm text-ink-700 hover:border-sage-300 hover:bg-sage-50 hover:text-ink-900 transition shadow-chip"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
