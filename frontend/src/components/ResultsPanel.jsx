import { useEffect, useState } from 'react';
import ListingCard from './ListingCard.jsx';

// Right-side results panel for the guided-intake view.
//
//   * Before intake is complete it shows a progress placeholder (which of the
//     three values the assistant still needs) — no listing cards yet.
//   * Once complete it slides in the matching cards with a gentle stagger.

export default function ResultsPanel({
  listings,
  loading,
  complete,
  collected,
  hoverId,
  setHoverId,
  onReset,
}) {
  // Re-key the list each time it changes so the entry animation re-fires.
  const [animKey, setAnimKey] = useState(0);
  useEffect(() => {
    setAnimKey((k) => k + 1);
  }, [listings]);

  // Until the assistant has budget + bedrooms + distance, keep the results
  // column in its "still chatting" placeholder state.
  if (!complete) {
    return <IntakePlaceholder collected={collected} />;
  }

  return (
    <div className="flex flex-col h-full bg-cream-50/40 results-reveal">
      {/* Header */}
      <div className="px-5 sm:px-8 pt-6 pb-4 flex items-baseline justify-between">
        <div>
          <h2 className="text-lg font-semibold text-ink-900 tracking-tight">
            {loading ? 'Searching Davis…' : `${listings.length} matches`}
          </h2>
          <p className="text-xs text-ink-500 mt-0.5">
            Closest to campus first · Davis, CA
          </p>
        </div>
        {!loading && listings.length > 0 && (
          <span className="text-[11px] uppercase tracking-wider text-ink-300">
            live results
          </span>
        )}
      </div>

      {/* Cards */}
      <div className="flex-1 overflow-y-auto px-5 sm:px-8 pb-8 space-y-3">
        {loading && <SkeletonList />}

        {!loading && listings.length === 0 && <EmptyState onReset={onReset} />}

        {!loading &&
          listings.map((l, i) => (
            <div
              key={`${animKey}-${l._id}`}
              className="results-card-enter"
              style={{ animationDelay: `${Math.min(i, 6) * 60}ms` }}
            >
              <ListingCard
                listing={l}
                highlighted={hoverId === l._id}
                onHover={() => setHoverId(l._id)}
                onLeave={() => setHoverId(null)}
              />
            </div>
          ))}
      </div>
    </div>
  );
}

// Shown while the assistant is still collecting the three required values.
// Each row ticks green as its value lands so the user sees progress.
function IntakePlaceholder({ collected }) {
  const c = collected || {};
  const rows = [
    {
      label: 'Budget',
      done: c.budget != null,
      value: c.budget != null ? `under $${Number(c.budget).toLocaleString()}` : null,
    },
    {
      label: 'Bedrooms',
      done: c.bedrooms != null,
      value:
        c.bedrooms != null
          ? c.bedrooms === 0
            ? 'studio'
            : `${c.bedrooms} bedroom${c.bedrooms === 1 ? '' : 's'}`
          : null,
    },
    {
      label: 'Distance from campus',
      done: c.distance != null,
      value: c.distance != null ? `within ${c.distance} miles` : null,
    },
  ];

  return (
    <div className="flex flex-col h-full items-center justify-center bg-cream-50/40 px-6 text-center">
      <div className="text-4xl mb-3">🔎</div>
      <h2 className="text-lg font-semibold text-ink-900 tracking-tight">
        Let’s narrow it down
      </h2>
      <p className="text-sm text-ink-500 mt-1 max-w-xs">
        Answer a couple of quick questions on the left and your matches will
        appear here.
      </p>

      <div className="mt-6 w-full max-w-xs space-y-2">
        {rows.map((r) => (
          <div
            key={r.label}
            className={`flex items-center gap-3 rounded-2xl border px-4 py-3 text-left transition ${
              r.done
                ? 'bg-white border-sage-200 shadow-soft'
                : 'bg-white/60 border-ink-100'
            }`}
          >
            <span
              className={`w-5 h-5 shrink-0 rounded-full grid place-items-center text-white text-[11px] ${
                r.done ? 'bg-sage-500' : 'bg-ink-100 text-ink-300'
              }`}
            >
              {r.done ? '✓' : ''}
            </span>
            <div className="min-w-0">
              <div className="text-xs font-medium text-ink-900">{r.label}</div>
              <div className="text-[11px] text-ink-500 truncate">
                {r.value || 'Not set yet'}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function SkeletonList() {
  return (
    <div className="space-y-3">
      {[0, 1, 2, 3].map((i) => (
        <div
          key={i}
          className="bg-white rounded-2xl border border-ink-100 p-2.5 flex gap-3 animate-pulse"
        >
          <div className="w-40 h-32 sm:w-44 sm:h-36 rounded-xl bg-ink-100/70" />
          <div className="flex-1 py-1 space-y-2">
            <div className="h-3.5 bg-ink-100/70 rounded w-3/4" />
            <div className="h-3 bg-ink-100/60 rounded w-1/2" />
            <div className="h-4 bg-ink-100/70 rounded w-1/3 mt-2" />
            <div className="flex gap-1.5 mt-3">
              <div className="h-5 bg-ink-100/60 rounded-full w-16" />
              <div className="h-5 bg-ink-100/60 rounded-full w-20" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function EmptyState({ onReset }) {
  return (
    <div className="text-center py-14 px-4 bg-white rounded-2xl border border-ink-100 shadow-soft">
      <div className="text-3xl mb-2">🏠</div>
      <p className="text-sm font-medium">No matches just yet</p>
      <p className="text-xs text-ink-500 mt-1 max-w-xs mx-auto">
        Try a different prompt on the left — e.g. “pet-friendly 1 bedroom under
        $2,000” or “sublease near campus”.
      </p>
      <button onClick={onReset} className="btn-ghost mt-4 text-xs">
        Start a new chat
      </button>
    </div>
  );
}
