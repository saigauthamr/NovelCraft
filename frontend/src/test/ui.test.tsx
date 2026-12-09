import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GraphVisualizer } from '../components/GraphVisualizer'
import { KBApprovalModal } from '../components/KBApprovalModal'

describe('KBApprovalModal', () => {
  it('submits approved major facts, rejected minor facts, retractions, and voice rules', () => {
    const onSubmit = vi.fn()
    render(
      <KBApprovalModal
        sceneSummary="Mara hides the compass."
        candidateFacts={[
          {
            id: 'cf1',
            tier: 'major',
            entity_kind: 'StateAssertion',
            subject_name: 'Mara',
            predicate: 'POSSESSES',
            value: 'Compass',
            summary: 'Mara possesses the brass compass.',
          },
          {
            id: 'cf2',
            tier: 'minor',
            entity_kind: 'StateAssertion',
            subject_name: 'Mara',
            predicate: 'MOOD',
            value: 'Tired',
            summary: 'Mara feels tired.',
          },
        ]}
        retractionCandidates={[
          { assertion_id: 'sa_old', subject_name: 'Mara', predicate: 'LOCATION', value: 'Tavern' },
        ]}
        proposedVoiceRules={['Keep dialogue crisp.']}
        onSubmit={onSubmit}
        onClose={() => {}}
      />,
    )

    // Reject the minor fact (second Reject button)
    const rejectButtons = screen.getAllByRole('button', { name: 'Reject' })
    fireEvent.click(rejectButtons[1])

    fireEvent.click(screen.getByRole('button', { name: /Commit to Neo4j/i }))
    expect(onSubmit).toHaveBeenCalledWith({
      approved_fact_ids: ['cf1'],
      rejected_fact_ids: ['cf2'],
      approved_retraction_ids: ['sa_old'],
      approved_voice_rules: ['Keep dialogue crisp.'],
      rejected_voice_rules: [],
    })
  })
})

describe('GraphVisualizer', () => {
  it('renders nodes and fires selection callback', () => {
    const onSelect = vi.fn()
    render(
      <GraphVisualizer
        nodes={[
          { id: 'e1', label: 'Mara', kind: 'Character', summary: 'Captain' },
          { id: 'e2', label: 'Pier Seven', kind: 'Location', summary: 'Dock' },
        ]}
        edges={[{ source: 'e1', target: 'e2', type: 'AT', summary: 'Docked' }]}
        selectedId={null}
        onSelect={onSelect}
      />,
    )
    fireEvent.click(screen.getByText('Mara'))
    expect(onSelect).toHaveBeenCalledWith('e1')
  })
})
