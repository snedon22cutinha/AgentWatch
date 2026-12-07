/** Mirrors backend `app/schemas/project.py`. */

export interface Project {
  id: string;
  name: string;
  description: string | null;
  is_demo: boolean;
  /** Days telemetry is kept; null = forever. */
  retention_days: number | null;
  /** The signed-in user's role. */
  role: "owner" | "viewer";
  created_at: string;
  updated_at: string;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string | null;
  added_at: string;
}
