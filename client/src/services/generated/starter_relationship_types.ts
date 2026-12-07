// Generated from server/app/relationships/type_service.py STARTER_TYPES. Do not edit.
import type { RelationshipTypeCreate } from './relationship_type_create'
export const starterRelationshipTypes = {
  derived_from: {
    label: 'is derived from',
    description: 'Indicates that the subject originates from or is based on the object.',
    inverse_label: 'is source of',
    key: 'derived_from',
  },
  is_a: {
    label: 'is a kind of',
    description: 'Indicates that the subject is a subtype or specialization of the object.',
    inverse_label: 'has subtype',
    key: 'is_a',
  },
  part_of: {
    label: 'is part of',
    description: 'Indicates that the subject is a constituent part of the object.',
    inverse_label: 'has part',
    key: 'part_of',
  },
  related_to: {
    label: 'is related to',
    description: 'Indicates a general association between the subject and the object.',
    inverse_label: 'is related to',
    key: 'related_to',
  },
} as const satisfies Record<
  string,
  Pick<RelationshipTypeCreate, 'key' | 'label' | 'description' | 'inverse_label'>
>
