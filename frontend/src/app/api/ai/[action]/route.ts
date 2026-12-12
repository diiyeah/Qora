import { NextResponse } from 'next/server';
import { backendFailureResponse, fetchBackend, getBackendBaseUrl } from '@/lib/backendProxy';

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export async function POST(
  request: Request,
  { params }: { params: Promise<{ action: string }> }
) {
  const backendBaseUrl = getBackendBaseUrl();
  try {
    const { action } = await params;
    const body: unknown = await request.json();

    if (isRecord(body) && isRecord(body.circuit)) {
      const circuit = body.circuit;

      if (!circuit.metadata) {
        circuit.metadata = {
          framework: 'qiskit',
          task_id: null,
        };
      }

      if (!Array.isArray(circuit.gates)) {
        circuit.gates = [];
      } else {
        circuit.gates = circuit.gates.map(
          (gate: unknown, idx: number) => {
            const gateRecord = isRecord(gate) ? gate : {};

            return {
              name: gateRecord.name,
              qubits: gateRecord.qubits || [],
              params: gateRecord.params || [],
              layer: gateRecord.layer ?? idx,
            };
          }
        );
      }

      if (!Array.isArray(circuit.measurements)) {
        circuit.measurements = [];
      }
    }

    const backendRes = await fetchBackend(
      `${backendBaseUrl}/api/ai/${action}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
      }
    );

    const rawText = await backendRes.text();

    try {
      const data: unknown = JSON.parse(rawText);

      return NextResponse.json(data, {
        status: backendRes.status,
      });
    } catch {
      return NextResponse.json(
        {
          error: {
            type: 'backend_response_error',
            message:
              rawText ||
              'Invalid response from quantum backend',
          },
        },
        { status: backendRes.status || 500 }
      );
    }
  } catch (error: unknown) {
    return backendFailureResponse(error);
  }
}
