import ChatPanel from './ChatPanel.jsx';
import ResultsPanel from './ResultsPanel.jsx';

// Two-column post-search shell: guided chat on the left, listing results on
// the right. The results column stays in a "still collecting" placeholder
// state until the assistant has budget + bedrooms + distance, at which point
// the listing cards slide in.

export default function ChatResultsLayout({
  messages,
  collected,
  complete,
  listings,
  loading,
  hoverId,
  setHoverId,
  onSubmit,
  onChipClick,
  onReset,
}) {
  return (
    <div className="flex-1 flex flex-col lg:flex-row min-h-0 h-full overflow-hidden bg-cream-50/30">
      {/* Chat panel — fixed-ish width on desktop, full-width on mobile */}
      <div className="lg:w-[460px] xl:w-[520px] lg:min-h-0 lg:h-full max-h-[55vh] lg:max-h-none overflow-hidden border-b lg:border-b-0 border-ink-100">
        <ChatPanel
          messages={messages}
          loading={loading}
          onSubmit={onSubmit}
          onChipClick={onChipClick}
          onReset={onReset}
        />
      </div>

      {/* Results panel — fills remaining width */}
      <div className="flex-1 min-h-0 lg:h-full overflow-hidden">
        <ResultsPanel
          listings={listings}
          loading={loading}
          complete={complete}
          collected={collected}
          hoverId={hoverId}
          setHoverId={setHoverId}
          onReset={onReset}
        />
      </div>
    </div>
  );
}
