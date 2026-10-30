/** Ctrl+Enter in a dialog with a form presses its main button (spec 001 §8). */

/** An open dialog: the card's own shortcuts (spec 008) stay off meanwhile. */
export const dialogOpen = () => document.querySelector('[role="dialog"]') !== null

export function installDialogSubmit() {
  window.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || !(e.ctrlKey || e.metaKey)) return
    const dialogs = document.querySelectorAll('[role="dialog"]')
    const dialog = (e.target as Element | null)?.closest?.('[role="dialog"]') ?? dialogs[dialogs.length - 1]
    if (!dialog) return
    e.preventDefault()
    const button = dialog.querySelector<HTMLButtonElement>('[data-modal-submit]')
    if (button && !button.disabled && !button.dataset.loading) button.click()
  })
}
