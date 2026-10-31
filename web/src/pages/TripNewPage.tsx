import { useNavigate } from 'react-router'
import { BackLink } from '../components'
import { t } from '../texts'
import { TripForm } from '../trip-form/TripForm'
import { emptyTrip } from '../trip-form/values'

export function TripNewPage() {
  const navigate = useNavigate()
  return (
    <>
      <BackLink fallback="/trips" />
      <TripForm
        title={t.newTrip}
        initial={emptyTrip()}
        onSaved={(number) =>
          navigate(`/trips/${number}`, { replace: true, state: { notice: t.tripSaved(number) } })
        }
      />
    </>
  )
}
