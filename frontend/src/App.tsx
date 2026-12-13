import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Toaster } from 'react-hot-toast';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { WorkspaceProvider } from './context/WorkspaceContext';
import { AppLayout } from './layouts/AppLayout';
import { PublicLayout } from './layouts/PublicLayout';
import { AnalysisPage } from './pages/AnalysisPage';
import { DashboardPage } from './pages/DashboardPage';
import { FindingsPage } from './pages/FindingsPage';
import { HistoryPage } from './pages/HistoryPage';
import { LandingPage } from './pages/LandingPage';
import { ReportPage } from './pages/ReportPage';
import { ReviewPage } from './pages/ReviewPage';
import { SettingsPage } from './pages/SettingsPage';
import { UploadPage } from './pages/UploadPage';
import { VerificationPage } from './pages/VerificationPage';
import { WorkspacePage } from './pages/WorkspacePage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <WorkspaceProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<PublicLayout />}>
              <Route path="/" element={<LandingPage />} />
            </Route>

            <Route element={<AppLayout />}>
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/upload" element={<UploadPage />} />
              <Route path="/workspace" element={<WorkspacePage />} />
              <Route path="/analysis" element={<AnalysisPage />} />
              <Route path="/findings" element={<FindingsPage />} />
              <Route path="/review" element={<ReviewPage />} />
              <Route path="/verification" element={<VerificationPage />} />
              <Route path="/reports" element={<ReportPage />} />
              <Route path="/notebooks/:notebookId" element={<WorkspacePage />} />
              <Route path="/notebooks/:notebookId/analysis" element={<AnalysisPage />} />
              <Route path="/notebooks/:notebookId/findings" element={<FindingsPage />} />
              <Route path="/notebooks/:notebookId/review" element={<ReviewPage />} />
              <Route
                path="/notebooks/:notebookId/verification"
                element={<VerificationPage />}
              />
              <Route path="/notebooks/:notebookId/reports" element={<ReportPage />} />
              <Route path="/history" element={<HistoryPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Route>

            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </BrowserRouter>

        <Toaster
          position="bottom-right"
          toastOptions={{
            style: {
              background: '#FCFBF8',
              color: '#14181F',
              border: '1px solid #C8C0AC',
              fontSize: '13px',
              boxShadow: '0 8px 24px -8px rgba(20, 24, 31, 0.16)',
            },
          }}
        />
      </WorkspaceProvider>
    </QueryClientProvider>
  );
}

export default App;
