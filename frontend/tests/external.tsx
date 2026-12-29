import '@mantine/core/styles.css'
import { MantineProvider } from '@mantine/core'
import { ModalsProvider } from '@mantine/modals'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router'
import { ApplyModal } from '../src/components/Application'
import { Layout } from '../src/components/Layout'
import { ManualSourceEditor } from '../src/components/ManualSourceEditor'
import { MoveVacancy } from '../src/components/ManualSourceSelect'
import { CvListPage } from '../src/pages/CvListPage'
import { ExternalCvPage } from '../src/pages/ExternalCvPage'

createRoot(document.getElementById('root')!, {
  onUncaughtError(error) {
    document.body.dataset.renderError = String(error)
  },
}).render(
  <MemoryRouter>
    <QueryClientProvider client={new QueryClient()}>
      <MantineProvider>
        <ModalsProvider>
          {location.search === '?library' ? <CvListPage /> : location.search === '?sources' ? (
            <>
              <ManualSourceEditor />
              <MoveVacancy vacancy={{ id: 5, source_id: 'manual' }} />
            </>
          ) : location.search === '?layout' ? <Layout /> : location.search === '?apply'
            ? <ApplyModal vacancyId={5} opened onClose={() => {}} />
            : <ExternalCvPage />}
        </ModalsProvider>
      </MantineProvider>
    </QueryClientProvider>
  </MemoryRouter>,
)
