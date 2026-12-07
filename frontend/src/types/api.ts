/** Mirrors backend `app/core/errors.py` error envelope and `app/schemas/common.py`. */

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: unknown;
  };
}

/** One entry of a 422 `validation_error` details list. */
export interface ValidationErrorDetail {
  field: string;
  message: string;
  type: string;
}

/** Offset pagination envelope (`Page[T]`). */
export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
