import { useHealth } from "../api/hooks/useHealth";

export default function HomePage() {
  const health = useHealth();

  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-semibold text-gray-900">Workflow Engine</h1>
      <p className="mt-4 text-sm text-gray-700" role="status">
        {health.isPending && "Checking API…"}
        {health.isSuccess && (
          <>
            API status: <span className="font-medium text-green-700">{health.data.status}</span>
          </>
        )}
        {health.isError && (
          <span className="text-red-700">API unreachable: {health.error.message}</span>
        )}
      </p>
    </main>
  );
}
