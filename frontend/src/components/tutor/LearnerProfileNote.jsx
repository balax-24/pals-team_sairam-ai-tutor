import React, { useEffect, useState } from 'react';
import { tutoringService } from '../../services/tutoringService';

/** Shows what the tutor takes from the learner's profile. Renders nothing when the link is switched off. */
export default function LearnerProfileNote() {
  const [profile, setProfile] = useState(null);

  useEffect(() => {
    let active = true;
    tutoringService
      .learnerProfile()
      .then((res) => active && setProfile(res.data))
      .catch(() => {}); // the tutor works without it
    return () => {
      active = false;
    };
  }, []);

  if (!profile || profile.status === 'off') return null;

  return (
    <section aria-labelledby="profile-h" className="paper-slip p-5 sm:p-6 space-y-3">
      <h2 id="profile-h" className="font-heading text-lg font-bold text-ink">
        Your learner profile
      </h2>
      {profile.status === 'found' ? <Details profile={profile} /> : <p className="text-sm text-ink-muted">{MESSAGES[profile.status]}</p>}
    </section>
  );
}

const MESSAGES = {
  missing: 'You do not have a learner profile yet. It starts with your first result in this course.',
  unavailable: 'Your learner profile cannot be reached right now. The tutor still works, and your results will be added later.',
};

function Details({ profile }) {
  return (
    <>
      <dl className="grid gap-x-6 gap-y-2 text-sm text-ink sm:grid-cols-[max-content_1fr]">
        <dt className="font-medium">How you like explanations</dt>
        <dd>{profile.explanation_preference || 'Not answered yet'}</dd>
        <dt className="font-medium">Work on next</dt>
        <dd>
          {profile.focus.length ? (
            <ul className="space-y-1">
              {profile.focus.map((f) => (
                <li key={f.name}>{f.name}</li>
              ))}
            </ul>
          ) : (
            'Nothing stands out yet'
          )}
        </dd>
      </dl>
      <p className="text-xs text-ink-muted">Your results here update this profile. Answers given after help are saved but do not change your level.</p>
    </>
  );
}
