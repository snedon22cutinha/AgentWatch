/** Mirrors backend `app/schemas/project.py`. */

export interface Project {
  id: string;
  name: string;
  description: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}
