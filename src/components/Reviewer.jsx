import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { KeyRound, LogOut } from 'lucide-react';
import { Logo } from './Logo.jsx';
import { Notice } from './ui.jsx';
import { api, getToken, signIn, signOut, upgradeToken } from '../api.js';

const ReviewerCtx = createContext({ isReviewer: false, enabled: false, open: () => {}, signOut: () => {} });

export function ReviewerProvider({ children }) {
  const [state, setState] = useState({ isReviewer: false, enabled: false, checked: false });
  const [dialog, setDialog] = useState(false);
  const again = useRef(null);

  const check = useCallback(async () => {
    clearTimeout(again.current);
    try {
      const r = await api('/auth/check');
      setState({ isReviewer: r.reviewer, enabled: r.enabled, checked: true });
    } catch (err) {
      setState((s) => ({ ...s, checked: true }));
      // The server was waking up: a reviewer who is still signed in must not look signed out until they reload.
      if (err.transient && getToken()) again.current = setTimeout(check, 10000);
    }
  }, []);

  useEffect(() => {
    upgradeToken().finally(check);
    const on = () => check();
    window.addEventListener('greenorb:token', on);
    return () => {
      clearTimeout(again.current);
      window.removeEventListener('greenorb:token', on);
    };
  }, [check]);

  const value = {
    ...state,
    open: () => setDialog(true),
    signOut,
  };
  return (
    <ReviewerCtx.Provider value={value}>
      {children}
      {dialog && <TokenDialog onClose={() => setDialog(false)} enabled={state.enabled} />}
    </ReviewerCtx.Provider>
  );
}

export const useReviewer = () => useContext(ReviewerCtx);

function TokenDialog({ onClose, enabled }) {
  const [token, setTok] = useState('');
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(token);
      onClose();
    } catch (err) {
      setError(
        err.status === 401 ? 'That token was not accepted. Check for extra spaces and try again.'
          : err.status === 503 ? 'Reviewer sign-in is turned off on this server (ADMIN_TOKEN is not set).' : err.message,
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal" onSubmit={save} aria-labelledby="rv-title">
        <div className="modal-body">
          <Logo height={26} />
          <h2 id="rv-title" style={{ marginTop: 6 }}>Sign in as reviewer</h2>
          <p className="small muted">
            Reviewers can add reports, confirm or dismiss flags, and correct figures. Paste the reviewer token your
            administrator gave you. You stay signed in on this browser for 12 hours; the token itself is not kept.
          </p>
          {!enabled && <Notice tone="warn">Reviewer sign-in is turned off on this server.</Notice>}
          <div className="field">
            <label htmlFor="tok">Reviewer token</label>
            <input id="tok" className="input" type="password" autoFocus autoComplete="off" value={token} onChange={(e) => setTok(e.target.value)} />
          </div>
          {error && <Notice tone="error">{error}</Notice>}
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!token.trim() || busy}>{busy ? 'Checking…' : 'Sign in'}</button>
        </div>
      </form>
    </div>
  );
}

export function ReviewerButton() {
  const r = useReviewer();
  if (r.isReviewer) {
    return (
      <button className="who" onClick={r.signOut} title="Sign out of reviewer mode on this browser">
        <span className="avatar" aria-hidden>RV</span>
        <span className="rv-label"><b>Reviewer</b><small>Click to sign out</small></span>
        <LogOut aria-hidden className="rv-label" />
      </button>
    );
  }
  return (
    <button className="btn" onClick={r.open} aria-label="Reviewer sign-in">
      <KeyRound aria-hidden /> <span className="rv-label">Reviewer sign-in</span>
    </button>
  );
}
