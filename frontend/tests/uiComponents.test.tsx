import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it } from 'vitest';
import { setUseMocksPreference } from '../src/api/serviceAdapter';
import { WorkspaceProvider } from '../src/context/WorkspaceContext';
import { AppLayout } from '../src/layouts/AppLayout';
import { AnalysisPage } from '../src/pages/AnalysisPage';
import { UploadPage } from '../src/pages/UploadPage';
import { WorkspacePage } from '../src/pages/WorkspacePage';

function renderWithProviders(initialPath: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <WorkspaceProvider>
        <MemoryRouter initialEntries={[initialPath]}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/upload" element={<UploadPage />} />
              <Route path="/notebooks/:notebookId" element={<WorkspacePage />} />
              <Route path="/notebooks/:notebookId/analysis" element={<AnalysisPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </WorkspaceProvider>
    </QueryClientProvider>,
  );
}

describe('NotebookGuard UI compliance', () => {
  beforeEach(() => {
    setUseMocksPreference(true);
  });

  it('defaults run_baseline and allow_ai consent checkboxes to unchecked on AnalysisPage', async () => {
    renderWithProviders('/notebooks/nb-04-hardcoded-path/analysis');

    const checkboxes = await screen.findAllByRole('checkbox');
    expect(checkboxes).toHaveLength(2);
    for (const cb of checkboxes) {
      expect(cb).not.toBeChecked();
    }
  });

  it('defaults Allow AI-assisted analysis and Run original notebook checkboxes to unchecked on UploadPage', () => {
    renderWithProviders('/upload');

    const aiCb = screen.getByLabelText(/Allow AI-assisted analysis/i);
    const baselineCb = screen.getByLabelText(/Run original notebook/i);
    expect(aiCb).not.toBeChecked();
    expect(baselineCb).not.toBeChecked();
  });

  it('renders hover-expandable icon-only navigation rail (w-[68px] hover:w-64)', () => {
    renderWithProviders('/upload');

    const rail = screen.getByLabelText('Collapsible navigation rail');
    expect(rail.className).toContain('w-[68px]');
    expect(rail.className).toContain('hover:w-64');
  });

  it('displays 1-based cell indices and Historical Output labels in Workspace', async () => {
    renderWithProviders('/notebooks/nb-04-hardcoded-path');

    expect(await screen.findByText('Cell #1')).toBeInTheDocument();
    expect(screen.getByText('Cell #5')).toBeInTheDocument();
    expect(screen.getAllByText(/Historical Output/i).length).toBeGreaterThan(0);
  });
});
