import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api, errorDetails, ApiError, type ParsedUpload } from '../api'
import { BackLink } from '../components'
import { useSingleFlight } from '../hooks'
import { t } from '../texts'
import { TripForm } from '../trip-form/TripForm'
import { emptyTrip } from '../trip-form/values'

export function TripNewPage() {
  const navigate = useNavigate()
  const once = useSingleFlight()
  const [source, setSource] = useState<ParsedUpload | null>(null)
  const parse = useMutation({ mutationFn: api.parseUpload, onSuccess: setSource })
  const fileErrors = parse.error instanceof ApiError ? parse.error.errors : []

  const loader = (
    <div className="excel-loader">
      <p className="muted small">{source ? t.loadedFrom(source.file_name) : t.fromExcelHint}</p>
      {source && source.warnings.length > 0 && (
        <div className="warning" role="status">
          <p>{t.fileWarnings}:</p>
          <ul className="error-list">
            {source.warnings.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
      <label className={`button secondary${parse.isPending ? ' disabled' : ''}`}>
        {parse.isPending ? t.reading : source ? t.otherFile : t.fromExcel}
        <input
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          hidden
          disabled={parse.isPending}
          onChange={(event) => {
            const file = event.target.files?.[0]
            event.target.value = '' // the same file can be chosen again after fixing it
            if (file) once(() => parse.mutateAsync(file))
          }}
        />
      </label>
      {parse.isError && (
        <div className="field-error" role="alert">
          <p>{errorDetails(parse.error).message}</p>
          {fileErrors.length > 0 && (
            <ol className="error-list">
              {fileErrors.map((line, index) => (
                <li key={index}>{line}</li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  )

  return (
    <>
      <BackLink fallback="/trips" />
      <TripForm
        key={source?.upload_id ?? 'manual'}
        title={t.newTrip}
        initial={source?.values ?? emptyTrip()}
        uploadId={source?.upload_id}
        intro={loader}
        onSaved={(number) =>
          navigate(`/trips/${number}`, { replace: true, state: { notice: t.tripSaved(number) } })
        }
      />
    </>
  )
}
