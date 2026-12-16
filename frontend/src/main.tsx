import '@mantine/core/styles.css'
import '@mantine/dates/styles.css'
import '@mantine/notifications/styles.css'
import './index.css'

import { type CSSVariablesResolver, MantineProvider, type MantineTheme, createTheme } from '@mantine/core'
import { ModalsProvider } from '@mantine/modals'
import { Notifications, notifications } from '@mantine/notifications'
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { Navigate, RouterProvider, createBrowserRouter } from 'react-router'

import { ApiError } from './api/client'
import { Layout } from './components/Layout'
import { AnalystPage } from './pages/AnalystPage'
import { ReviewPage } from './pages/ReviewPage'
import { InterviewPage } from './pages/InterviewPage'
import { InterviewSessionPage } from './pages/InterviewSessionPage'
import { BoardPage } from './pages/BoardPage'
import { CvListPage } from './pages/CvListPage'
import { CvProfilePage } from './pages/CvProfilePage'
import { CvTemplatesPage } from './pages/CvTemplatesPage'
import { ExternalCvPage } from './pages/ExternalCvPage'
import { CvDocumentPage } from './pages/CvDocumentPage'
import { CvFilePage, CvSnapshotPage } from './pages/CvSnapshotPage'
import { CvVariantPage } from './pages/CvVariantPage'
import { CvTailorPage } from './pages/CvTailorPage'
import { CvComparePage } from './pages/CvComparePage'
import { ComparePage } from './pages/ComparePage'
import { FeedPage } from './pages/FeedPage'
import { SourcesPage } from './pages/SourcesPage'
import { StatsPage } from './pages/StatsPage'
import { GenerationsPage } from './pages/GenerationsPage'
import { VacancyPage } from './pages/VacancyPage'
import { ChatPage } from './pages/ChatPage'
import { ChatsPage } from './pages/ChatsPage'
import { installDialogSubmit } from './lib/dialogs'

// CodeMirror is heavy and only needed on the settings page.
const SettingsPage = lazy(() => import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage })))

const QUERY_ERROR = 'query-error'
let queryErrorShown = false
/** Errors already shown (or shown in place): a `mutateAsync` nobody caught doesn't show them twice. */
const reported = new WeakSet<Error>()

const errorMessage = (error: Error) => [error.message, ...(error instanceof ApiError ? error.errors : [])].join('\n')

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false } },
  // A failed load is never silent: the page may still show the old data or nothing at all
  // (a list without its own error state). One notification for all failed queries — while the
  // API restarts every query on the page fails — and it goes once loading works again.
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (query.meta?.silent) return
      const message = errorMessage(error)
      notifications.show({ id: QUERY_ERROR, color: 'red', title: 'Не удалось загрузить данные', message, autoClose: 8000 })
      notifications.update({ id: QUERY_ERROR, message })
      queryErrorShown = true
    },
    onSuccess: () => {
      if (!queryErrorShown) return
      queryErrorShown = false
      notifications.hide(QUERY_ERROR)
    },
  }),
  // Every failed mutation shows a notification unless the caller handles it in place.
  mutationCache: new MutationCache({
    onError: (error, _vars, _ctx, mutation) => {
      reported.add(error)
      if (mutation.meta?.silent) return
      notifications.show({ color: 'red', title: 'Ошибка', message: errorMessage(error), autoClose: 8000 })
    },
  }),
})

// A request outside React Query that nobody caught — a button's direct `api()` call — still
// shows its error instead of failing silently.
window.addEventListener('unhandledrejection', (event) => {
  const error = event.reason
  if (!(error instanceof ApiError) || reported.has(error)) return
  event.preventDefault()
  notifications.show({ color: 'red', title: 'Ошибка', message: errorMessage(error), autoClose: 8000 })
})

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <FeedPage /> },
      { path: '/feed/:sourceId', element: <FeedPage /> },
      { path: '/vacancies/:id', element: <VacancyPage /> },
      { path: '/vacancies/:id/chat/:chatId?', element: <ChatPage /> },
      { path: '/chats/:chatId?', element: <ChatsPage /> },
      { path: '/compare', element: <ComparePage /> },
      { path: '/applications', element: <BoardPage /> },
      { path: '/review', element: <ReviewPage /> },
      { path: '/stats', element: <StatsPage /> },
      { path: '/analyst', element: <AnalystPage /> },
      { path: '/interview', element: <InterviewPage /> },
      { path: '/interview/:id', element: <InterviewSessionPage /> },
      { path: '/generations', element: <GenerationsPage /> },
      { path: '/cv', element: <CvListPage /> },
      { path: '/cv/profile/:tab?', element: <CvProfilePage /> },
      { path: '/cv/templates/:id?', element: <CvTemplatesPage /> },
      { path: '/cv/external', element: <ExternalCvPage /> },
      { path: '/cv/snapshots/:id', element: <CvSnapshotPage /> },
      { path: '/cv/files/:id', element: <CvFilePage /> },
      { path: '/cv/documents/:id', element: <CvDocumentPage /> },
      { path: '/cv/compare', element: <CvComparePage /> },
      { path: '/cv/:id/tailor', element: <CvTailorPage /> },
      { path: '/cv/:id', element: <CvVariantPage /> },
      { path: '/sources/:sourceId?', element: <SourcesPage /> },
      { path: '/runs', element: <SourcesPage /> },
      { path: '/settings', element: <Suspense><SettingsPage /></Suspense> },
      { path: '/settings/sources', element: <Navigate to="/sources" replace /> },
      { path: '/settings/chat', element: <Navigate to="/settings/llm" replace /> },
      { path: '/settings/:tab', element: <Suspense><SettingsPage /></Suspense> },
    ],
  },
])

// Hints go under the field: a row of inputs stays aligned whether or not a field has a hint.
const belowHint = { defaultProps: { inputWrapperOrder: ['label', 'input', 'description', 'error'] } }
// The «soft» look (spec 001 §8.0): violet accent, lavender page, borderless cards — see index.css.
const theme = createTheme({
  primaryColor: 'lavender',
  primaryShade: { light: 6, dark: 5 },
  colors: {
    lavender: ['#f0edfd', '#e0dafc', '#c3b8f9', '#a99cf7', '#8f7ff3', '#7c6af0', '#6d5ae6', '#5e4bd6', '#4c3bb3', '#3b2d8c'],
    // Violet-graphite dark scale: body dark-7, cards dark-6, borders dark-4, text dark-0.
    dark: ['#dddbeb', '#b9b6cc', '#8d8aa2', '#5f5c72', '#3a3847', '#2e2c39', '#211f2a', '#16151c', '#121117', '#0c0b10'],
  },
  defaultRadius: 'md',
  radius: { xs: '4px', sm: '6px', md: '10px', lg: '16px', xl: '20px' },
  spacing: { xs: '10px', sm: '14px', md: '20px', lg: '24px', xl: '32px' },
  components: {
    ...Object.fromEntries(
      ['Autocomplete', 'DateInput', 'FileInput', 'JsonInput', 'MultiSelect', 'NumberInput', 'Select', 'TagsInput', 'TextInput', 'Textarea', 'InputWrapper']
        .map((name) => [name, belowHint]),
    ),
    // Dropdowns mount on opening (B62): kept mounted, each hidden one is positioned (and re-rendered)
    // as soon as its field appears — the main cost of opening the filters and the resume companies.
    Combobox: { defaultProps: { keepMounted: false } },
    Button: { defaultProps: { radius: 1000 } },
    Badge: { defaultProps: { tt: 'none' } },
    Card: { defaultProps: { radius: 'lg' } },
    Modal: { defaultProps: { radius: 'xl' } },
  },
})

/**
 * «Light» variant (badges, light buttons, alerts) as in the mockup (spec 001 §8.0): the colour at
 * ~13% (dark scheme ~19%) behind text of the same colour, darkened (lightened in the dark scheme).
 */
function lightVariant(theme: MantineTheme, scheme: 'light' | 'dark') {
  const vars: Record<string, string> = {}
  for (const [name, shades] of Object.entries(theme.colors)) {
    if (name === 'dark') continue
    const c = shades[6]
    const [bg, hover] = scheme === 'light' ? [13, 18] : [19, 25]
    vars[`--mantine-color-${name}-light`] = `color-mix(in srgb, ${c} ${bg}%, transparent)`
    vars[`--mantine-color-${name}-light-hover`] = `color-mix(in srgb, ${c} ${hover}%, transparent)`
    vars[`--mantine-color-${name}-light-color`] = scheme === 'light'
      ? `color-mix(in srgb, ${c} 82%, black)`
      : `color-mix(in srgb, ${c} 70%, white)`
    vars[`--mantine-color-${name}-outline`] = scheme === 'light' ? c : `color-mix(in srgb, ${c} 70%, white)`
    vars[`--mantine-color-${name}-outline-hover`] = `color-mix(in srgb, ${c} ${bg}%, transparent)`
  }
  // The accent keeps its own violet as the text colour.
  vars['--mantine-color-lavender-light-color'] = scheme === 'light' ? '#6d5ae6' : '#a99cf7'
  vars['--mantine-color-lavender-outline'] = scheme === 'light' ? '#6d5ae6' : '#a99cf7'
  return vars
}

const cssVariablesResolver: CSSVariablesResolver = (theme) => ({
  variables: {},
  light: {
    ...lightVariant(theme, 'light'),
    // Soft text instead of pure black: default buttons read as the mockup's muted labels.
    '--mantine-color-default-color': '#4f4b63',
    '--mantine-color-bright': '#47425c',
    '--va-strong': '#47425c',
    '--mantine-color-body': '#f4f3fa',
    '--mantine-color-text': '#1e1b2e',
    '--mantine-color-dimmed': '#77738c',
    '--mantine-color-placeholder': '#a29fb6',
    '--mantine-color-default-border': '#dcd9e8',
    '--mantine-color-default-hover': '#ebe9f5',
    '--mantine-color-anchor': '#5a46d4',
    '--va-surface': '#ffffff',
    '--va-card-shadow': '0 1px 2px rgba(40, 30, 90, 0.05), 0 4px 14px rgba(40, 30, 90, 0.05)',
    '--va-nav-active-bg': '#ffffff',
    '--va-nav-active-color': '#5a46d4',
    '--va-nav-active-shadow': '0 1px 3px rgba(40, 30, 90, 0.08)',
    '--va-col-bg': '#ebe9f5',
    '--va-tooltip-bg': '#2b2838',
    '--va-tooltip-color': '#f4f3fa',
  },
  dark: {
    ...lightVariant(theme, 'dark'),
    '--mantine-color-default-color': '#b9b6cc',
    '--mantine-color-bright': '#c9c6db',
    '--va-strong': '#c9c6db',
    '--mantine-color-anchor': '#a99cf7',
    '--va-surface': 'var(--mantine-color-dark-6)',
    '--va-card-shadow': '0 1px 2px rgba(0, 0, 0, 0.3)',
    '--va-nav-active-bg': '#262433',
    '--va-nav-active-color': '#b7abf9',
    '--va-nav-active-shadow': 'none',
    '--va-col-bg': '#1b1a23',
    '--va-tooltip-bg': '#3a3847',
    '--va-tooltip-color': '#eceaf6',
  },
})

installDialogSubmit()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} defaultColorScheme="auto">
      <QueryClientProvider client={queryClient}>
        <ModalsProvider labels={{ confirm: 'Подтвердить', cancel: 'Отмена' }}>
          <Notifications position="top-right" />
          <RouterProvider router={router} />
        </ModalsProvider>
      </QueryClientProvider>
    </MantineProvider>
  </StrictMode>,
)
