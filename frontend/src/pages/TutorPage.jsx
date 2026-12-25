import React, { useEffect, useState } from 'react';
import { ChalkboardTeacher, Lightbulb, PencilLine } from '@phosphor-icons/react';
import { curriculumService } from '../services/curriculumService';
import { tutoringService } from '../services/tutoringService';
import QuestionView from '../components/assessment/QuestionView';
import Button from '../components/ui/Button';
import PageHeader from '../components/ui/PageHeader';
import RichText from '../components/ui/RichText';
import Toast from '../components/ui/Toast';

const asProblem = (q) => ({
  id: q.activity_id,
  title: q.title,
  difficulty: q.difficulty,
  description_md: q.prompt,
  question: { format: q.format, multi: q.multi, options: q.options },
});

export default function TutorPage() {
  const [topics, setTopics] = useState([]);
  const [concept, setConcept] = useState('');
  const [question, setQuestion] = useState('');
  const [lesson, setLesson] = useState(null);
  const [practice, setPractice] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    curriculumService
      .getCourseTopics()
      .then((res) => setTopics(res.data.topics))
      .catch((e) => setError(e.message || 'Could not load the course concepts. Refresh to try again.'));
  }, []);

  const run = async (kind, call, show) => {
    setBusy(kind);
    setError(null);
    try {
      show((await call()).data);
    } catch (e) {
      setError(e.message || 'The tutor could not answer. Your work is unaffected; please try again.');
    } finally {
      setBusy(null);
    }
  };

  const explain = (e) => {
    e.preventDefault();
    run('explain', () => tutoringService.simplifyConcept({ concept, question: question.trim() }), setLesson);
  };
  const practise = () => run('practice', () => tutoringService.practiceQuestions({ concept }), setPractice);

  return (
    <div className="space-y-8 max-w-[900px]">
      <PageHeader
        icon={ChalkboardTeacher}
        title="Tutor"
        meta="Explains and practises with you · never grades"
        description="Pick a concept to have it explained, or practise what your report says to work on next."
      />

      <form onSubmit={explain} className="paper-slip p-5 sm:p-6 space-y-4">
        <label className="block text-sm font-medium text-ink space-y-1.5">
          <span>Concept</span>
          <select
            value={concept}
            onChange={(e) => setConcept(e.target.value)}
            className="block w-full px-3 py-2 text-[15px] bg-paper-card border-[1.5px] border-ink rounded-[var(--radius-card)]"
          >
            <option value="">My next priorities (practice only)</option>
            {topics.map((t) => (
              <option key={t.id} value={t.code}>
                {t.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm font-medium text-ink space-y-1.5">
          <span>What is confusing you? (optional)</span>
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={1000}
            rows={2}
            className="block w-full px-3 py-2 text-[15px] bg-paper-card border-[1.5px] border-ink rounded-[var(--radius-card)]"
          />
        </label>
        <div className="flex flex-wrap gap-2.5">
          <Button type="submit" variant="primary" icon={Lightbulb} loading={busy === 'explain'} disabled={!concept || Boolean(busy)}>
            Explain concept
          </Button>
          <Button variant="highlighter" icon={PencilLine} loading={busy === 'practice'} disabled={Boolean(busy)} onClick={practise}>
            {concept ? 'Practise concept' : 'Practise priorities'}
          </Button>
        </div>
        <p className="text-xs text-ink-muted">
          After an explanation, your next answers on that concept are marked as assisted until you get one right.
        </p>
      </form>

      {error && <Toast tone="error" message={error} onDismiss={() => setError(null)} />}

      {lesson && (
        <section aria-label="Explanation" className="paper-slip p-5 sm:p-6 space-y-3 page-enter">
          <div className="text-base text-ink leading-relaxed">
            <RichText text={lesson.content} />
          </div>
          <Source fallback={lesson.is_fallback} />
        </section>
      )}

      {practice && (
        <section aria-labelledby="practice-h" className="space-y-4 page-enter">
          <div className="pb-2 ink-rule-b">
            <h2 id="practice-h" className="font-heading text-2xl font-bold text-ink">
              Practice
            </h2>
            <p className="text-sm text-ink-muted">{practice.selection_reason}</p>
          </div>
          {practice.questions
            .filter((q) => q.activity_id)
            .map((q) => (
              <QuestionView key={q.activity_id} problem={asProblem(q)} onResult={() => {}} />
            ))}
          <Source fallback={practice.is_fallback} />
        </section>
      )}
    </div>
  );
}

function Source({ fallback }) {
  return (
    <p className="pt-2 hairline-t font-mono text-[11px] text-ink-muted">
      {fallback ? 'From the built-in course material' : 'Written by the AI tutor · may contain mistakes'} · not a grade
    </p>
  );
}
