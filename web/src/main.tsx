/// <reference types="vite/client" />
import React, { lazy, Suspense } from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import './design/tokens.css';
import './design/app.css';

// Agentation (dev-only UI feedback toolbar for coding agents). The DEV check is static, so the
// production build drops this import entirely; nothing is sent anywhere (no endpoint/webhook).
const Agentation = import.meta.env.DEV
  ? lazy(() => import('agentation').then(m => ({ default: m.Agentation })))
  : null;

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
    {Agentation && <Suspense fallback={null}><Agentation appName="RCI" /></Suspense>}
  </React.StrictMode>,
);
