import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router'
import { api } from '../api'
import { BackLink, ErrorState, Loading } from '../components'
import { t } from '../texts'
import { TripForm } from '../trip-form/TripForm'

export function TripEditPage() {
  const navigate = useNavigate()
  const number = Number(useParams().number)
  const valid = Number.isInteger(number) && number > 0
  const input = useQuery({
    queryKey: ['trip-input', number],
    queryFn: () => api.tripInput(number),
    enabled: valid,
    gcTime: 0, // always start from the stored trip
  })

  let content
  if (!valid) content = <p className="state">{t.tripNotFound}</p>
  else if (input.isPending) content = <Loading />
  else if (input.isError) content = <ErrorState error={input.error} onRetry={() => input.refetch()} />
  else
    content = (
      <TripForm
        title={t.editTrip(number)}
        initial={input.data}
        originalNumber={number}
        onSaved={(saved) =>
          navigate(`/trips/${saved}`, { replace: true, state: { notice: t.tripSaved(saved) } })
        }
      />
    )
  return (
    <>
      <BackLink fallback={valid ? `/trips/${number}` : '/trips'} />
      {content}
    </>
  )
}
