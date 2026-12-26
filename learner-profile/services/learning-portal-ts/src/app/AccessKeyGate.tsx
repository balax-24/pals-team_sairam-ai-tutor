"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { getAccessKey, KEY_NEEDED, setAccessKey } from "@/lib/api";

/** Asks for the instructor key when the API needs one, and offers sign-out while a key is in use. */
export default function AccessKeyGate() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [signedIn, setSignedIn] = useState(false);
  const [rejected, setRejected] = useState(false);
  const [key, setKey] = useState("");

  useEffect(() => {
    setSignedIn(Boolean(getAccessKey()));
    const ask = () => {
      if (getAccessKey()) setRejected(true);
      setAccessKey("");
      setSignedIn(false);
      if (dialog.current && !dialog.current.open) dialog.current.showModal();
    };
    window.addEventListener(KEY_NEEDED, ask);
    return () => window.removeEventListener(KEY_NEEDED, ask);
  }, []);

  const open = (e: FormEvent) => {
    e.preventDefault();
    setAccessKey(key.trim());
    window.location.reload();
  };
  const signOut = () => {
    setAccessKey("");
    window.location.reload();
  };

  return (
    <>
      {signedIn && (
        <button type="button" onClick={signOut} className="px-3 py-1.5 rounded border border-white/40 hover:bg-white/10 text-xs font-medium">
          Sign out
        </button>
      )}
      <dialog ref={dialog} aria-labelledby="key-title" className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-lg p-6 text-slate-800 backdrop:bg-black/50">
        <form onSubmit={open} className="space-y-4">
          <h2 id="key-title" className="text-lg font-bold">Enter the instructor key</h2>
          <p className="text-sm text-slate-600">This portal shows student data, so it needs the instructor key.</p>
          {rejected && <p role="alert" className="text-sm font-medium text-[#B84A27]">That key was not accepted. Check it and try again.</p>}
          <label className="block space-y-1 text-sm font-medium">
            <span>Instructor key</span>
            <input
              type="password"
              autoComplete="off"
              required
              value={key}
              onChange={(e) => setKey(e.target.value)}
              className="block w-full rounded border border-slate-400 px-3 py-2"
            />
          </label>
          <button type="submit" className="rounded bg-[#0F6A6B] px-4 py-2 text-sm font-semibold text-white hover:bg-[#0c5556]">
            Open portal
          </button>
        </form>
      </dialog>
    </>
  );
}
