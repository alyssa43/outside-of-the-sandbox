import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { SUGGESTED_QUESTIONS } from '../data/suggestedQuestions'
import IncidentAssistant from './IncidentAssistant'

const renderAssistant = (props: Partial<ComponentProps<typeof IncidentAssistant>> = {}) => {
  const onSend = vi.fn(() => 'sent' as const)
  const onSelectSuggestion = vi.fn()
  const onClear = vi.fn()
  render(
    <IncidentAssistant
      isAvailable
      messages={[]}
      isLoading={false}
      isResponding={false}
      onSend={onSend}
      onSelectSuggestion={onSelectSuggestion}
      onClear={onClear}
      {...props}
    />,
  )
  return { onSend, onSelectSuggestion, onClear, user: userEvent.setup() }
}

const input = () => screen.getByRole('textbox', { name: 'Ask about the incident' })
const sendButton = () => screen.getByRole('button', { name: 'Send message' })

describe('IncidentAssistant', () => {
  it('sends the trimmed question and clears the draft', async () => {
    const { onSend, user } = renderAssistant()

    await user.type(input(), '  What happened?  {Enter}')

    expect(onSend).toHaveBeenCalledWith('What happened?')
    expect(input()).toHaveValue('')
  })

  it('sends suggested questions by their id', async () => {
    const { onSelectSuggestion, user } = renderAssistant()
    const [first] = SUGGESTED_QUESTIONS

    await user.click(screen.getByRole('button', { name: first.question }))

    expect(onSelectSuggestion).toHaveBeenCalledWith(first.id, first.question)
  })

  it('only enables Send once there is something to send', async () => {
    const { user } = renderAssistant()
    expect(sendButton()).toBeDisabled()

    await user.type(input(), '   ')
    expect(sendButton()).toBeDisabled()

    await user.type(input(), 'hi')
    expect(sendButton()).toBeEnabled()
  })

  it('preserves an oversized draft and explains how to fix it', async () => {
    const onSend = vi.fn(() => 'too-long' as const)
    const user = userEvent.setup()
    render(
      <IncidentAssistant
        isAvailable
        messages={[]}
        isLoading={false}
        isResponding={false}
        onSend={onSend}
        onSelectSuggestion={vi.fn()}
        onClear={vi.fn()}
      />,
    )

    await user.type(input(), 'An oversized question')
    await user.click(sendButton())

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Sorry, your message is too long. Please shorten or rephrase your question and try again.',
    )
    expect(input()).toHaveValue('An oversized question')
    expect(input()).toHaveAttribute('aria-invalid', 'true')
  })

  it('shows Clear only when there is history and clears the draft with it', async () => {
    const { rerender } = render(
      <IncidentAssistant
        isAvailable
        messages={[]}
        isLoading={false}
        isResponding={false}
        onSend={vi.fn()}
        onSelectSuggestion={vi.fn()}
        onClear={vi.fn()}
      />,
    )
    expect(screen.queryByRole('button', { name: 'Clear' })).not.toBeInTheDocument()

    const onClear = vi.fn()
    rerender(
      <IncidentAssistant
        isAvailable
        messages={[{ id: 0, role: 'user', content: 'Earlier question' }]}
        isLoading={false}
        isResponding={false}
        onSend={vi.fn()}
        onSelectSuggestion={vi.fn()}
        onClear={onClear}
      />,
    )

    const user = userEvent.setup()
    await user.type(input(), 'unfinished draft')
    await user.click(screen.getByRole('button', { name: 'Clear' }))

    expect(onClear).toHaveBeenCalledOnce()
    expect(input()).toHaveValue('')
  })

  it('disables Clear while an answer is streaming', () => {
    renderAssistant({
      messages: [{ id: 0, role: 'user', content: 'Question' }],
      isResponding: true,
    })

    expect(screen.getByRole('button', { name: 'Clear' })).toBeDisabled()
  })

  it('keeps Clear available when the assistant is unavailable', () => {
    renderAssistant({
      isAvailable: false,
      messages: [{ id: 0, role: 'user', content: 'Question' }],
    })

    expect(screen.getByRole('button', { name: 'Clear' })).toBeEnabled()
  })

  it('blocks sending while an answer is still streaming', async () => {
    const { onSend, user } = renderAssistant({ isResponding: true })

    await user.type(input(), 'next question{Enter}')

    expect(sendButton()).toBeDisabled()
    expect(onSend).not.toHaveBeenCalled()
  })

  it('disables everything and explains why when unavailable', () => {
    renderAssistant({ isAvailable: false })

    expect(screen.getByRole('status')).toHaveTextContent('temporarily unavailable')
    expect(input()).toBeDisabled()
    expect(sendButton()).toBeDisabled()
    for (const { question } of SUGGESTED_QUESTIONS) {
      expect(screen.getByRole('button', { name: question })).toBeDisabled()
    }
  })

  it('renders citations as links that open in a new tab', () => {
    renderAssistant({
      messages: [{ id: 0, role: 'assistant', content: 'Per the report [OpenAI ↗](https://openai.com/report), yes.' }],
    })

    const link = screen.getByRole('link', { name: 'OpenAI ↗' })
    expect(link).toHaveAttribute('href', 'https://openai.com/report')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('shows the typing indicator while waiting for the first chunk', () => {
    renderAssistant({ isLoading: true, messages: [{ id: 0, role: 'user', content: 'hi' }] })

    expect(screen.getByLabelText('Assistant is typing')).toBeInTheDocument()
  })
})
