export default function execute(db, query, params) {
  const result = JSON.parse(db.execute(query, params ? JSON.stringify(params) : null));
  if (result.error) throw new Error(result.error.message || JSON.stringify(result.error));
  return result.rows;
}
