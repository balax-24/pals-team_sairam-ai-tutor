import apiClient from './apiClient';
import { currentLearnerId } from './authStore';

// A local model can take up to a minute, so tutor calls wait longer than the 15 s default.
const SLOW = { timeout: 90000 };

export const tutoringService = {
  /**
   * Asks for a hint. The server decides the strongest level the learner may have and may return a lower one.
   * The result is wording, never a grade.
   */
  async requestScaffold({ learnerId = currentLearnerId(), problemId, currentCode, requestedLevel, compilerError, runtimeError, failingTestInput }) {
    const res = await apiClient.post(
      '/tutoring/hint',
      {
        student_id: learnerId,
        activity_id: problemId,
        scaffold_level: requestedLevel,
        current_code: currentCode,
        compiler_error: compilerError || null,
        runtime_error: runtimeError || null,
        failing_input: failingTestInput || null,
      },
      SLOW
    );
    const d = res.data;
    return {
      success: res.success,
      data: {
        level: d.scaffold_level,
        requested_level: requestedLevel,
        level_reason: d.metadata?.level_reason || '',
        hint_text: d.content,
        is_llm_generated: !d.is_fallback,
        pedagogical_strategy: d.pedagogical_strategy,
      },
    };
  },

  /** Explains a validation, runtime or check failure, citing the real error text. */
  async explainError({ learnerId = currentLearnerId(), problemId, code, compilerError, runtimeError, failedCheck }) {
    return await apiClient.post(
      '/tutoring/explain-error',
      {
        student_id: learnerId,
        activity_id: problemId,
        code,
        compiler_error: compilerError || null,
        runtime_error: runtimeError || null,
        failing_test_details: failedCheck || null,
      },
      SLOW
    );
  },

  /** One chat message. The server keeps the conversation and returns its id in `metadata`. */
  async chat({ learnerId = currentLearnerId(), message, conversationId, activityId, concept, code }) {
    return await apiClient.post(
      '/tutoring/chat',
      {
        student_id: learnerId,
        message,
        conversation_id: conversationId || null,
        activity_id: activityId || null,
        concept: concept || null,
        current_code: code || '',
      },
      SLOW
    );
  },

  async latestChat({ learnerId = currentLearnerId(), activityId }) {
    return await apiClient.get('/tutoring/chat', { params: { student_id: learnerId, activity_id: activityId || undefined } });
  },

  /** What the tutor knows from the learner's Team 1 profile. `status` is off, unavailable, missing or found. */
  async learnerProfile({ learnerId = currentLearnerId() } = {}) {
    return await apiClient.get('/tutoring/learner-profile', { params: { student_id: learnerId } });
  },

  async simplifyConcept({ learnerId = currentLearnerId(), concept }) {
    return await apiClient.post(
      '/tutoring/simplify-concept',
      { student_id: learnerId, concept_name: concept },
      SLOW
    );
  },

  /** Without a concept, the server follows the next priorities in the learner's report. */
  async practiceQuestions({ learnerId = currentLearnerId(), concept, count = 3 }) {
    return await apiClient.post(
      '/tutoring/practice-questions',
      { student_id: learnerId, target_concept: concept || null, count },
      { timeout: 240000 }
    );
  },

  /** Diagnoses likely misconceptions from student code and errors (rule-based). */
  async diagnoseMisconceptions({ code, problemId, compilerError, failingTestInput }) {
    return await apiClient.post('/tutoring/diagnose', {
      code,
      problem_id: problemId,
      compiler_error: compilerError,
      failing_test_input: failingTestInput,
    });
  },
};
