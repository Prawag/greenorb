import React, { Suspense, lazy } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { ReviewerProvider } from './components/Reviewer.jsx';
import { Frame } from './components/Frame.jsx';
import Home from './pages/Home.jsx';

// The overview ships with the first bundle (its globe loads separately, see Home.jsx).
// Every other page loads on first visit, so charts and forms don't slow the landing page.
const Directory = lazy(() => import('./pages/Directory.jsx'));
const Company = lazy(() => import('./pages/Company.jsx'));
const Report = lazy(() => import('./pages/Report.jsx'));
const Review = lazy(() => import('./pages/Review.jsx'));
const Ingest = lazy(() => import('./pages/Ingest.jsx'));
const NotFound = lazy(() => import('./pages/NotFound.jsx'));
const Evidence = lazy(() => import('./pages/Evidence.jsx'));
const Updates = lazy(() => import('./pages/Updates.jsx'));
const Products = lazy(() => import('./pages/Products.jsx'));
const Pipeline = lazy(() => import('./pages/Pipeline.jsx'));

export default function App() {
  return (
    <ReviewerProvider>
      <Frame>
        <Suspense fallback={<div className="page-loading" aria-busy="true" />}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/companies" element={<Directory />} />
            <Route path="/companies/:slug" element={<Company />} />
            <Route path="/reports/:id" element={<Report />} />
            <Route path="/reports/:id/pages/:page" element={<Evidence />} />
            <Route path="/review" element={<Review />} />
            <Route path="/pipeline" element={<Pipeline />} />
            <Route path="/ingest" element={<Ingest />} />
            <Route path="/updates" element={<Updates />} />
            <Route path="/products" element={<Products />} />
            <Route path="/globe" element={<Navigate to="/" replace />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
      </Frame>
    </ReviewerProvider>
  );
}
