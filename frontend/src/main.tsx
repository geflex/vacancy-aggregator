import '@mantine/core/styles.css'
import '@mantine/dates/styles.css'
import '@mantine/notifications/styles.css'
import './index.css'

import { MantineProvider, createTheme } from '@mantine/core'
import { ModalsProvider } from '@mantine/modals'
import { Notifications, notifications } from '@mantine/notifications'
import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { Navigate, RouterProvider, createBrowserRouter } from 'react-router'

import { ApiError } from './api/client'
import { Layout } from './components/Layout'
import { BoardPage } from './pages/BoardPage'
import { CvListPage } from './pages/CvListPage'
import { CvProfilePage } from './pages/CvProfilePage'
import { CvTemplatesPage } from './pages/CvTemplatesPage'
import { CvDocumentPage } from './pages/CvDocumentPage'
import { CvFilePage, CvSnapshotPage } from './pages/CvSnapshotPage'
import { CvVariantPage } from './pages/CvVariantPage'
import { ComparePage } from './pages/ComparePage'
import { FeedPage } from './pages/FeedPage'
import { SourcesPage } from './pages/SourcesPage'
import { StatsPage } from './pages/StatsPage'
import { GenerationsPage } from './pages/GenerationsPage'
import { VacancyPage } from './pages/VacancyPage'
import { installDialogSubmit } from './lib/dialogs'

// CodeMirror is heavy and only needed on the settings page.
const SettingsPage = lazy(() => import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage })))

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false } },
  // Every failed mutation shows a notification unless the caller handles it in place.
  mutationCache: new MutationCache({
    onError: (error, _vars, _ctx, mutation) => {
      if (mutation.meta?.silent) return
      const errors = error instanceof ApiError ? error.errors : []
      notifications.show({
        color: 'red',
        title: 'Ошибка',
        message: [error.message, ...errors].join('\n'),
        autoClose: 8000,
      })
    },
  }),
})

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <FeedPage /> },
      { path: '/feed/:sourceId', element: <FeedPage /> },
      { path: '/vacancies/:id', element: <VacancyPage /> },
      { path: '/compare', element: <ComparePage /> },
      { path: '/applications', element: <BoardPage /> },
      { path: '/stats', element: <StatsPage /> },
      { path: '/generations', element: <GenerationsPage /> },
      { path: '/cv', element: <CvListPage /> },
      { path: '/cv/profile/:tab?', element: <CvProfilePage /> },
      { path: '/cv/templates/:id?', element: <CvTemplatesPage /> },
      { path: '/cv/snapshots/:id', element: <CvSnapshotPage /> },
      { path: '/cv/files/:id', element: <CvFilePage /> },
      { path: '/cv/documents/:id', element: <CvDocumentPage /> },
      { path: '/cv/:id', element: <CvVariantPage /> },
      { path: '/sources/:sourceId?', element: <SourcesPage /> },
      { path: '/runs', element: <SourcesPage /> },
      { path: '/settings', element: <Suspense><SettingsPage /></Suspense> },
      { path: '/settings/sources', element: <Navigate to="/sources" replace /> },
      { path: '/settings/:tab', element: <Suspense><SettingsPage /></Suspense> },
    ],
  },
])

// Hints go under the field: a row of inputs stays aligned whether or not a field has a hint.
const belowHint = { defaultProps: { inputWrapperOrder: ['label', 'input', 'description', 'error'] } }
const theme = createTheme({
  primaryColor: 'indigo',
  // Dark scheme a step darker than Mantine's: body #1f1f1f, surfaces below it too (spec §8).
  colors: {
    dark: ['#C9C9C9', '#b8b8b8', '#828282', '#696969', '#3a3a3a', '#333333', '#282828', '#1f1f1f', '#1a1a1a', '#121212'],
  },
  defaultRadius: 'md',
  components: Object.fromEntries(
    ['Autocomplete', 'DateInput', 'FileInput', 'JsonInput', 'MultiSelect', 'NumberInput', 'Select', 'TagsInput', 'TextInput', 'Textarea', 'InputWrapper']
      .map((name) => [name, belowHint]),
  ),
})

installDialogSubmit()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="auto">
      <QueryClientProvider client={queryClient}>
        <ModalsProvider labels={{ confirm: 'Подтвердить', cancel: 'Отмена' }}>
          <Notifications position="top-right" />
          <RouterProvider router={router} />
        </ModalsProvider>
      </QueryClientProvider>
    </MantineProvider>
  </StrictMode>,
)
