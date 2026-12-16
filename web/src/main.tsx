/// <reference types="vite/client" />
import React, { lazy, Suspense } from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import './design/tokens.css';
import './design/tailwind.css'; // Tailwind (theme, preflight, base, utilities)

// Agentation (dev-only UI feedback toolbar for coding agents). The DEV check is static, so the
// production build drops this import entirely; nothing is sent anywhere (no endpoint/webhook).
const Agentation = import.meta.env.DEV
  ? lazy(() => import('agentation').then(m => ({ default: m.Agentation })))
  : null;
// Dev-only component catalogue at /dev/components; same static DEV check drops it from builds.
const Catalogue = import.meta.env.DEV && location.pathname === '/dev/components'
  ? lazy(() => import('./dev/Catalogue').then(m => ({ default: m.Catalogue })))
  : null;

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {Catalogue ? <Suspense fallback={null}><Catalogue /></Suspense> : <App />}
    {Agentation && <Suspense fallback={null}><Agentation appName="RCI" /></Suspense>}
  </React.StrictMode>,
);
