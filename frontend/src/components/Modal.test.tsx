import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Modal from './Modal'

// Modal skips elements with no layout box (getClientRects() is empty for display: none).
// jsdom does no layout, so every element would look invisible; give them all a box.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([{}] as unknown as DOMRectList)
})

const Harness = ({ onClose = () => {} }: { onClose?: () => void }) => {
  const [open, setOpen] = useState(false)
  const close = () => {
    onClose()
    setOpen(false)
  }

  return (
    <>
      <button onClick={() => setOpen(true)}>Open assistant</button>
      <button>Behind the dialog</button>
      <Modal open={open} onClose={close} labelledBy="dialog-title">
        <h2 id="dialog-title">Incident Assistant</h2>
        <button>First</button>
        <button disabled>Disabled</button>
        <div hidden>
          <button>Hidden</button>
        </div>
        <button>Last</button>
      </Modal>
    </>
  )
}

const openDialog = async () => {
  const user = userEvent.setup()
  render(<Harness />)
  await user.click(screen.getByRole('button', { name: 'Open assistant' }))
  return user
}

describe('Modal', () => {
  it('focuses the dialog when it opens', async () => {
    await openDialog()

    expect(screen.getByRole('dialog', { name: 'Incident Assistant' })).toHaveFocus()
  })

  it('closes on Escape and gives focus back to the trigger', async () => {
    const user = await openDialog()

    await user.keyboard('{Escape}')

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open assistant' })).toHaveFocus()
  })

  it('wraps Tab from the last control to the first, skipping disabled and hidden ones', async () => {
    const user = await openDialog()

    await user.tab()
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()

    await user.tab()
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()

    await user.tab()
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  })

  it('wraps Shift+Tab from the first control to the last', async () => {
    const user = await openDialog()

    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()

    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()

    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()
  })

  it('closes on a backdrop mousedown but not one inside the dialog', async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    render(<Harness onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: 'Open assistant' }))
    const dialog = screen.getByRole('dialog')

    fireEvent.mouseDown(dialog)
    expect(onClose).not.toHaveBeenCalled()

    fireEvent.mouseDown(dialog.parentElement as HTMLElement)
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
