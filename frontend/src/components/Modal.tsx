import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'

type ModalProps = {
  open: boolean
  onClose: () => void
  /** id of the element inside `children` that names the dialog, e.g. its heading. */
  labelledBy: string
  children: ReactNode
}

const FOCUSABLE_SELECTOR =
  'button, [href], input, textarea, select, [tabindex]:not([tabindex="-1"])'

// Only elements Tab can actually land on: a disabled control (e.g. the Send button with
// an empty draft) or a hidden one is skipped by the browser, so treating it as the
// first/last stop would let focus slip out of the dialog.
const getTabbableElements = (container: HTMLElement): HTMLElement[] =>
  Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (element) =>
      !element.matches(':disabled') && !element.closest('[hidden], [inert]') && element.getClientRects().length > 0,
  )

const Modal = ({ open, onClose, labelledBy, children }: ModalProps) => {
  const dialogRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<Element | null>(null)

  // On open: remember whatever had focus
  // On close: give focus back to that trigger
  useEffect(() => {
    if (!open) return

    triggerRef.current = document.activeElement
    dialogRef.current?.focus()

    return () => {
      // The trigger may have been removed while the dialog was open (e.g. the assistant
      // button hides when the assistant becomes unavailable); focusing it then would do nothing.
      const trigger = triggerRef.current
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus()
    }
  }, [open])

  // Escape closes the modal; Tab/Shift+Tab is trapped to the dialog's own
  // focusable elements so keyboard focus never escapes to the page behind it.
  useEffect(() => {
    if (!open) return

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
        return
      }

      if (event.key !== 'Tab' || !dialogRef.current) return

      const tabbable = getTabbableElements(dialogRef.current)
      if (tabbable.length === 0) {
        event.preventDefault()
        return
      }

      const first = tabbable[0]
      const last = tabbable[tabbable.length - 1]
      const current = document.activeElement

      // Focus isn't on a tabbable element: the dialog itself (focused on open), a control
      // that just became disabled, or somewhere outside. Bring it back in at the edge
      // matching the direction of travel.
      if (!(current instanceof HTMLElement) || !tabbable.includes(current)) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
      } else if (event.shiftKey && current === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && current === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [open, onClose])

  if (!open) return null

  return createPortal(
    // Closes only when the mousedown itself started on the backdrop, not when it
    // bubbled up from a drag-select that happened to end outside the dialog.
    <div
      className="modal-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div
        className="modal-dialog frosted"
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        ref={dialogRef}
        tabIndex={-1}
      >
        {children}
      </div>
    </div>,
    document.body,
  )
}

export default Modal
