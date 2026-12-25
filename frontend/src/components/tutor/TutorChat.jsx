import React, { useEffect, useRef, useState } from 'react';
import { ChatCircleText, PaperPlaneRight } from '@phosphor-icons/react';
import { tutoringService } from '../../services/tutoringService';
import Button from '../ui/Button';
import RichText from '../ui/RichText';
import Toast from '../ui/Toast';

/**
 * Chat with the tutor. With `activityId` it is about that coding task and follows the task's help level;
 * without it, it is about a concept. The server keeps the conversation.
 */
export default function TutorChat({ activityId = null, concept = '', getCode = () => '' }) {
  const [turns, setTurns] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState(null);
  const [error, setError] = useState(null);
  const logRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    tutoringService
      .latestChat({ activityId })
      .then(({ data }) => {
        if (cancelled) return;
        setTurns(data.turns);
        setConversationId(data.conversation_id);
      })
      .catch(() => {}); // an empty chat is still usable
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  useEffect(() => {
    // Show the newest question at the top, so its answer is read from the first line.
    const log = logRef.current;
    const newest = log?.lastElementChild;
    if (newest) log.scrollTop += newest.getBoundingClientRect().top - log.getBoundingClientRect().top - 12;
  }, [turns, pending]);

  const send = async () => {
    const message = draft.trim();
    if (!message || pending) return;
    setPending(message);
    setDraft('');
    setError(null);
    try {
      const { data } = await tutoringService.chat({ message, conversationId, activityId, concept, code: getCode() });
      setConversationId(data.metadata.conversation_id);
      setTurns((t) => [...t, { message, reply: data.content, scaffold_level: data.scaffold_level, is_fallback: data.is_fallback }]);
    } catch (e) {
      setDraft(message);
      setError(e.message || 'The tutor could not reply. Your message is still here, so you can send it again.');
    } finally {
      setPending(null);
    }
  };

  const startOver = () => {
    setTurns([]);
    setConversationId(null);
    setError(null);
  };

  return (
    <section aria-labelledby="chat-h" className="paper-slip overflow-hidden">
      <div className="px-5 py-3 bg-paper-muted ink-rule-b flex items-center justify-between gap-3">
        <h2 id="chat-h" className="flex items-center gap-2 font-heading text-lg font-bold text-ink">
          <ChatCircleText size={18} weight="regular" aria-hidden="true" />
          {activityId ? 'Ask about this task' : 'Ask the tutor'}
        </h2>
        {turns.length > 0 && (
          <Button variant="ghost" size="sm" onClick={startOver} disabled={Boolean(pending)}>
            Start new chat
          </Button>
        )}
      </div>

      {(turns.length > 0 || pending) && (
        <div ref={logRef} role="log" aria-live="polite" aria-label="Conversation" tabIndex={0} className="max-h-[440px] overflow-y-auto p-5 space-y-4">
          {turns.map((t, i) => (
            <Exchange key={i} message={t.message}>
              <RichText text={t.reply} />
              <p className="pt-2 font-mono text-[10px] text-ink-muted">
                {t.scaffold_level === 0
                  ? 'No help given'
                  : `${t.is_fallback ? 'Course notes' : 'AI tutor · may contain mistakes'} · next attempt counts as assisted`}
              </p>
            </Exchange>
          ))}
          {pending && <Exchange message={pending}>Thinking... this can take up to a minute.</Exchange>}
        </div>
      )}

      <form
        className="p-5 space-y-3 hairline-t"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        {error && <Toast tone="error" message={error} />}
        <label className="block text-sm font-medium text-ink space-y-1.5">
          <span>Your question</span>
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send();
              }
            }}
            maxLength={1000}
            rows={2}
            className="block w-full px-3 py-2 text-[15px] bg-paper-card border-[1.5px] border-ink rounded-[var(--radius-card)]"
          />
        </label>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-ink-muted">Chats are saved with your learning record.</p>
          <Button type="submit" size="sm" icon={PaperPlaneRight} loading={Boolean(pending)} disabled={!draft.trim()}>
            Send question
          </Button>
        </div>
      </form>
    </section>
  );
}

function Exchange({ message, children }) {
  return (
    <div className="space-y-2">
      <p className="ml-auto w-fit max-w-[85%] px-3.5 py-2 text-sm text-ink bg-highlighter/50 border-[1.5px] border-ink rounded-[var(--radius-card)] whitespace-pre-line break-words">
        <span className="sr-only">You: </span>
        {message}
      </p>
      <div className="max-w-[92%] px-3.5 py-2.5 text-sm text-ink leading-relaxed bg-paper-card border-[1.5px] border-hairline rounded-[var(--radius-card)] break-words">
        <span className="sr-only">Tutor: </span>
        {children}
      </div>
    </div>
  );
}
