import React from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App.jsx';
import './styles/global.css';

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    // After a deploy, an open tab may ask for a page chunk that no longer exists: reload once.
    if (/dynamically imported module|Importing a module script failed|Loading chunk/i.test(String(error?.message))) {
      try {
        if (!sessionStorage.getItem('greenorb.reloaded')) {
          sessionStorage.setItem('greenorb.reloaded', '1');
          window.location.reload();
          return;
        }
      } catch {
        /* storage unavailable: show the error */
      }
    }
    console.error('GreenOrb UI error:', error, info);
  }
  render() {
    if (this.state.error) {
      return (
        <div className="page">
          <h1>Something went wrong</h1>
          <p className="muted" style={{ margin: '12px 0 20px' }}>{String(this.state.error.message || this.state.error)}</p>
          <button className="btn btn-primary" onClick={() => window.location.assign('/')}>Back to the overview</button>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ErrorBoundary>
  </React.StrictMode>,
);

// v3 registered a service worker that cached stale bundles; remove it for returning visitors.
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations().then((rs) => rs.forEach((r) => r.unregister())).catch(() => {});
}
