import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ScaffoldingPanel from '../components/workspace/ScaffoldingPanel';
import TutorPage from '../pages/TutorPage';
import { assessmentService } from '../services/assessmentService';
import { curriculumService } from '../services/curriculumService';
import { tutoringService } from '../services/tutoringService';

afterEach(() => vi.restoreAllMocks());

const hint = (over) => ({ level: 1, requested_level: 3, level_reason: 'Based on 1 attempt.', hint_text: 'Which axis is it?', is_llm_generated: false, ...over });

describe('Hint ladder', () => {
  it('shows a hint under the rung that was clicked, and says when a lower rung was given', async () => {
    render(<ScaffoldingPanel onRequestHint={() => {}} activeHint={hint()} />);
    await userEvent.click(screen.getByRole('button', { name: /walk through the steps/i }));
    expect(screen.getByText('Which axis is it?')).toBeTruthy();
    expect(screen.getByText(/rung 1 is open to you for now/i)).toBeTruthy();
    expect(screen.getByText(/next attempt counts as assisted/i)).toBeTruthy();
  });

  it('says no help was given at level 0', async () => {
    render(<ScaffoldingPanel onRequestHint={() => {}} activeHint={hint({ level: 0, hint_text: 'Submit a first attempt.' })} />);
    await userEvent.click(screen.getByRole('button', { name: /walk through the steps/i }));
    expect(screen.getByText(/counts as independent/i)).toBeTruthy();
    expect(screen.queryByText(/counts as assisted/i)).toBeNull();
  });
});

describe('Tutor page', () => {
  beforeEach(() => {
    vi.spyOn(curriculumService, 'getCourseTopics').mockResolvedValue({ data: { topics: [{ id: 4, code: 'css_flexbox', name: 'CSS Flexbox' }] } });
  });

  it('explains the chosen concept', async () => {
    const spy = vi.spyOn(tutoringService, 'simplifyConcept').mockResolvedValue({ data: { content: 'Like a bookshelf.', is_fallback: true } });
    render(<TutorPage />);
    const explain = screen.getByRole('button', { name: /explain concept/i });
    expect(explain.disabled).toBe(true);
    await userEvent.selectOptions(await screen.findByLabelText('Concept'), await screen.findByRole('option', { name: 'CSS Flexbox' }));
    await userEvent.click(explain);
    expect(await screen.findByText(/like a bookshelf/i)).toBeTruthy();
    expect(spy).toHaveBeenCalledWith({ concept: 'css_flexbox', question: '' });
  });

  it('sends practice answers to the server for grading', async () => {
    vi.spyOn(tutoringService, 'practiceQuestions').mockResolvedValue({
      data: {
        is_fallback: true,
        selection_reason: 'From the next priorities in your report.',
        questions: [{ activity_id: 12, title: 'Axis', difficulty: 'Easy', prompt: 'Pick one', format: 'mcq', multi: false, options: [{ id: 'a', text: 'Row' }, { id: 'b', text: 'Column' }] }],
      },
    });
    const answer = vi.spyOn(assessmentService, 'answer').mockResolvedValue({ data: { is_correct: true, score: 100, explanation: 'Yes.', estimated_mastery: 0.5 } });
    render(<TutorPage />);
    await userEvent.click(screen.getByRole('button', { name: /practise priorities/i }));
    await userEvent.click(await screen.findByLabelText('Column'));
    await userEvent.click(screen.getByRole('button', { name: /check answer/i }));
    await waitFor(() => expect(answer).toHaveBeenCalledWith(expect.objectContaining({ problemId: 12, selected: ['b'] })));
  });

  it('shows a recoverable message when the tutor fails', async () => {
    vi.spyOn(tutoringService, 'practiceQuestions').mockRejectedValue({ message: 'Request timed out' });
    render(<TutorPage />);
    await userEvent.click(screen.getByRole('button', { name: /practise priorities/i }));
    expect((await screen.findByRole('alert')).textContent).toContain('Request timed out');
  });
});
