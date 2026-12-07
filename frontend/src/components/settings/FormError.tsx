import { getErrorMessage, getFieldErrors } from "@/api/errors";

/** Failure of a mutation, including which fields the server rejected. */
export function FormError({ error }: { error: unknown }) {
  if (!error) return null;
  const fields = Object.entries(getFieldErrors(error));
  return (
    <div role="alert" className="text-sm text-red-700">
      <p>{getErrorMessage(error)}</p>
      {fields.map(([field, message]) => (
        <p key={field}>
          {field}: {message}
        </p>
      ))}
    </div>
  );
}
