import { SimpleGrid, Stack, Text } from '@mantine/core'

import { CvPreview } from '../Preview'

export interface PdfSide {
  name: string
  url: string
  version: string
}

/** Two resumes as PDFs side by side; stacked on a narrow screen (spec 032 §5, 037 §5.1). */
export function PdfPair({ left, right }: { left: PdfSide; right: PdfSide }) {
  return (
    <SimpleGrid cols={{ base: 1, xl: 2 }} spacing="md">
      {[left, right].map((side, i) => (
        <Stack key={i} gap={4}>
          <Text size="sm" fw={500}>{side.name}</Text>
          <div className="pdf-compare"><CvPreview url={side.url} version={side.version} /></div>
        </Stack>
      ))}
    </SimpleGrid>
  )
}
