import { useEffect, useRef, useState } from 'react';
import { api } from '../api/client.js';
import HeroSearch from '../components/HeroSearch.jsx';
import ChatResultsLayout from '../components/ChatResultsLayout.jsx';

// Hone homepage — a guided AI-style housing assistant:
//
//   1. mode === 'hero'    — Layla-inspired landing with the big chat box +
//                           example prompt chips.
//   2. mode === 'explore' — Chat panel on the left collecting three values
//                           (budget, bedrooms, distance from campus). The
//                           results column only fills with listing cards once
//                           the assistant has all three.
//
// Every user turn (typed text OR a chip) goes through the same backend
// endpoint, POST /api/chat/search-intake, which parses the message, asks for
// whatever is still missing, and returns matching listings when complete.

const EMPTY_COLLECTED = { budget: null, bedrooms: null, distance: null };

export default function HomePage() {
  const [mode, setMode] = useState('hero');
  const [messages, setMessages] = useState([]); // [{ id, role, text }]
  const [collected, setCollected] = useState(EMPTY_COLLECTED);
  const [complete, setComplete] = useState(false);
  const [listings, setListings] = useState([]);
  const [loading, setLoading] = useState(false);
  const [hoverId, setHoverId] = useState(null);

  // Used to assign stable ids to chat messages without pulling in uuid.
  const msgIdRef = useRef(0);
  const nextMsgId = () => `m-${++msgIdRef.current}`;

  function hydrateMessages(rawMessages) {
    if (!Array.isArray(rawMessages)) return null;
    return rawMessages
      .filter((m) => m && (m.role === 'user' || m.role === 'assistant') && m.text)
      .map((m) => ({ id: nextMsgId(), role: m.role, text: m.text }));
  }

  // The Hone logo dispatches this event when it's clicked while already on the
  // homepage (a same-URL <Link> doesn't remount us), so we reset to the hero.
  useEffect(() => {
    const onReset = () => resetToHero();
    window.addEventListener('hone:home-reset', onReset);
    return () => window.removeEventListener('hone:home-reset', onReset);
  }, []);

  function appendMessage(role, text) {
    if (!text) return;
    setMessages((prev) => [...prev, { id: nextMsgId(), role, text }]);
  }

  // One conversational turn. Sends the user's message + what we've collected
  // so far; the backend returns the assistant reply, the updated fields, and
  // (only when all three are known) the matching listings.
  async function runIntake(userText, baseCollected, { newChat = false } = {}) {
    const text = (userText || '').trim();
    if (!text) return;
    appendMessage('user', text);
    setLoading(true);
    try {
      const data = await api.post('/chat/search-intake', {
        message: text,
        collected: baseCollected ?? collected,
        new_chat: newChat,
      });

      const syncedMessages = hydrateMessages(data?.messages);
      if (syncedMessages) {
        setMessages(syncedMessages);
      }

      setCollected(data?.collected || EMPTY_COLLECTED);
      if (!syncedMessages?.length) {
        appendMessage('assistant', data?.assistant || 'Okay.');
      }
      if (data?.complete) {
        setComplete(true);
        setListings(Array.isArray(data.listings) ? data.listings : []);
      } else {
        setComplete(false);
        setListings([]);
      }
    } catch (err) {
      // eslint-disable-next-line no-console
      console.error('[hone] intake failed:', err);
      appendMessage(
        'assistant',
        "Sorry — I'm having trouble reaching the housing service right now. " +
          'Make sure the backend is running on port 5050, then try again.'
      );
    } finally {
      setLoading(false);
    }
  }

  // Hero -> explore. Switch the layout first, then kick off the first turn
  // from a known-empty slate so the closure doesn't race the state update.
  function handleHeroSubmit(text) {
    setMode('explore');
    runIntake(text, EMPTY_COLLECTED, { newChat: true });
  }

  async function resetToHero() {
    try {
      await api.post('/chat/new', {});
    } catch (err) {
      // eslint-disable-next-line no-console
      console.warn('[hone] failed to reset backend chat state:', err);
    }
    setMessages([]);
    setCollected(EMPTY_COLLECTED);
    setComplete(false);
    setListings([]);
    setMode('hero');
  }

  if (mode === 'hero') {
    return (
      <div className="flex-1 flex flex-col">
        <HeroSearch
          onSubmit={handleHeroSubmit}
          onChipClick={(text) => handleHeroSubmit(text)}
        />
        <HeroFooterStrip />
      </div>
    );
  }

  return (
    <div className="flex flex-col flex-1 min-h-0 h-full overflow-hidden">
      <ChatResultsLayout
        messages={messages}
        collected={collected}
        complete={complete}
        listings={listings}
        loading={loading}
        hoverId={hoverId}
        setHoverId={setHoverId}
        onSubmit={(text) => runIntake(text)}
        onChipClick={(text) => runIntake(text)}
        onReset={resetToHero}
      />
    </div>
  );
}

// Marketing strip beneath the landing hero. Stays on the hero only — the
// post-search view has no room for it.
function HeroFooterStrip() {
  return (
    <section className="border-t border-ink-100/70 bg-white">
      <div className="max-w-[1300px] mx-auto px-6 sm:px-10 py-12 grid sm:grid-cols-3 gap-8">
        <Feature
          title="Built for Davis"
          body="Apartments, subleases, and student-friendly options scoped to UC Davis and the surrounding neighborhoods."
        />
        <Feature
          title="Real reviews"
          body="See ratings and verified resident reviews — no SEO-spam, no fake stars."
        />
        <Feature
          title="Commute-aware"
          body="Filter by bus time to campus so your morning starts somewhere you can actually live with."
        />
      </div>
    </section>
  );
}

function Feature({ title, body }) {
  return (
    <div>
      <div className="w-9 h-9 rounded-xl bg-sage-100 text-sage-700 grid place-items-center mb-3">
        <svg viewBox="0 0 24 24" className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <polyline points="20 6 9 17 4 12" />
        </svg>
      </div>
      <h3 className="font-semibold text-ink-900 text-sm">{title}</h3>
      <p className="text-sm text-ink-500 mt-1 leading-relaxed">{body}</p>
    </div>
  );
}
