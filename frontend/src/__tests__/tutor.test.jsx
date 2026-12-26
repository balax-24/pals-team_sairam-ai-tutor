import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ScaffoldingPanel from '../components/workspace/ScaffoldingPanel';
import LearnerProfileNote from '../components/tutor/LearnerProfileNote';
import TutorChat from '../components/tutor/TutorChat';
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

describe('Learner profile note', () => {
  const show = (data) => {
    vi.spyOn(tutoringService, 'learnerProfile').mockResolvedValue({ data });
    return render(<LearnerProfileNote />);
  };

  it('shows the preference and weak areas from the profile', async () => {
    show({ status: 'found', explanation_preference: 'Theory first', focus: [{ name: 'CSS Flexbox & Grid Layouts', concept_id: 'css_flexbox' }] });
    expect(await screen.findByText('Theory first')).toBeTruthy();
    expect(screen.getByText(/css flexbox & grid layouts/i)).toBeTruthy();
  });

  it('says the tutor still works when the profile cannot be reached', async () => {
    show({ status: 'unavailable', focus: [] });
    expect(await screen.findByText(/tutor still works/i)).toBeTruthy();
  });

  it('stays hidden when the link is off', async () => {
    const { container } = show({ status: 'off', focus: [] });
    await waitFor(() => expect(tutoringService.learnerProfile).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });
});

describe('Tutor page', () => {
  beforeEach(() => {
    vi.spyOn(tutoringService, 'learnerProfile').mockResolvedValue({ data: { status: 'off', focus: [] } });
    vi.spyOn(tutoringService, 'latestChat').mockResolvedValue({ data: { conversation_id: null, turns: [] } });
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
    expect(spy).toHaveBeenCalledWith({ concept: 'css_flexbox' });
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
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('region', { name: 'Practice' })));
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

describe('Tutor chat', () => {
  const reply = (content, over) => ({ data: { content, scaffold_level: 1, is_fallback: false, metadata: { conversation_id: 'c1' }, ...over } });
  const ask = async (text) => {
    await userEvent.type(screen.getByLabelText('Your question'), text);
    await userEvent.click(screen.getByRole('button', { name: /send question/i }));
  };

  it('continues the same conversation and sends the current code', async () => {
    vi.spyOn(tutoringService, 'latestChat').mockResolvedValue({ data: { conversation_id: null, turns: [] } });
    const spy = vi.spyOn(tutoringService, 'chat').mockResolvedValue(reply('Which axis?'));
    render(<TutorChat activityId={2} getCode={() => '.a{}'} />);
    await ask('help');
    expect(await screen.findByText(/which axis/i)).toBeTruthy();
    await ask('the main one');
    await waitFor(() => expect(spy).toHaveBeenLastCalledWith(expect.objectContaining({ message: 'the main one', conversationId: 'c1', activityId: 2, code: '.a{}' })));
  });

  it('shows the saved conversation and can start a new one', async () => {
    vi.spyOn(tutoringService, 'latestChat').mockResolvedValue({ data: { conversation_id: 'old', turns: [{ message: 'earlier question', reply: 'earlier reply', scaffold_level: 0, is_fallback: true }] } });
    render(<TutorChat />);
    expect(await screen.findByText(/earlier reply/)).toBeTruthy();
    expect(screen.getByText('No help given')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: /start new chat/i }));
    expect(screen.queryByText(/earlier reply/)).toBeNull();
  });

  it('keeps the message when sending fails', async () => {
    vi.spyOn(tutoringService, 'latestChat').mockRejectedValue({ message: 'offline' });
    vi.spyOn(tutoringService, 'chat').mockRejectedValue({ message: 'Request timed out' });
    render(<TutorChat />);
    await ask('why?');
    expect((await screen.findByRole('alert')).textContent).toContain('Request timed out');
    expect(screen.getByLabelText('Your question').value).toBe('why?');
  });
});
