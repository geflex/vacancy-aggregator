import { Badge, Tooltip } from '@mantine/core'
import { Link } from 'react-router';
import { usePlatformLabels } from '../../api/hooks/sources'

export function ExternalCvsBadge({ cvs, clickable, size = 'sm' }: { cvs: ExternalCv[]; clickable: boolean; size?: 'xs' | 'sm' }) {
  const labels = usePlatformLabels()
  if (!cvs.length) return null

  const groupedCvs = (cvs ?? []).reduce<Record<string, ExternalCv[]>>((acc, item) => {
    (acc[item.platform] ??= []).push(item);
    return acc;
  }, {});

  const baseProps = {siz: size, variant: "light", color: "green"}

  return (
    Object.entries(groupedCvs).map(([platform, platformCvs]) => (
      <Tooltip key={platform} multiline maw={420} label={platformCvs.map((cv) => <div key={cv.id}>{labels[cv.platform] ?? cv.platform}: {cv.name}</div>)}>
        {clickable ? (
          <Badge
            component={Link} 
            to={`/cv/external`} 
            style={{ cursor: 'pointer', flexShrink: 0 }} 
            {...baseProps}
          >
            {labels[platform] ?? platform}
          </Badge>
        ) : (
          <Badge
            style={{ flexShrink: 0 }} 
            {...baseProps}
          >
            {labels[platform] ?? platform}
          </Badge>
        )}
      </Tooltip>
    ))
  )
}


export interface ExternalCv {
  id: number
  name: string
  platform: string
}