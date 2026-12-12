import axios from 'axios';

// Types derived from Phase 1 schema
export interface CircuitSchema {
  num_qubits: number;
  num_clbits: number;
  gates: Array<{
    name: string;
    qubits: number[];
    params?: number[];
    layer?: number;
  }>;
  measurements: Array<{
    qubit: number;
    clbit: number;
  }>;
  metadata?: {
    framework?: string;
    task_id?: string | null;
  };
}

export interface SimulateRequest {
  circuit: CircuitSchema;
  backend: string;
  shots: number;
  noise?: Record<string, unknown>;
  confirm_cloud_submission?: boolean;
}

export interface CircuitMetrics {
  total_gates: number;
  qubits: number;
  depth: number;
  cnot_count: number;
  gate_types: Record<string, number>;
}

export interface SimulateResponse {
  counts: Record<string, number>;
  probabilities: Record<string, number>;
  ideal_probabilities?: Record<string, number>;
  statevector: Array<[number, number]>;
  per_gate_states?: Array<Array<{ theta: number; phi: number; r: number }>>;
  step_traces?: Array<{
    step: number;
    gate: string;
    qubits: number[];
    params?: number[];
    probabilities: Record<string, number>;
    bloch_vectors: Array<{ theta: number; phi: number; r: number }>;
  }>;
  metrics?: CircuitMetrics;
  noise_analysis?: {
    hellinger_fidelity?: number;
    tvd?: number;
  } | null;
  backend_info: Record<string, unknown>;
}

const apiClient = axios.create({
  baseURL: '/api',
  timeout: 60_000,
  headers: {
    'Content-Type': 'application/json',
  },
});

apiClient.interceptors.response.use(undefined, (error: unknown) => {
  if (axios.isAxiosError(error) && (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT')) {
    return Promise.reject(new Error('The quantum service took too long to respond. Please try again shortly.'));
  }
  return Promise.reject(error);
});

export const normalizeCircuit = (circuit?: CircuitSchema): CircuitSchema | undefined => {
  if (!circuit) return undefined;
  return {
    num_qubits: circuit.num_qubits || 2,
    num_clbits: circuit.num_clbits || 2,
    gates: (circuit.gates || []).map((g, idx) => ({
      name: g.name,
      qubits: g.qubits || [],
      params: g.params || [],
      layer: g.layer ?? idx,
    })),
    measurements: circuit.measurements || [],
    metadata: circuit.metadata || { framework: 'qiskit', task_id: null },
  };
};

apiClient.interceptors.request.use((config) => {
  const token = typeof window !== 'undefined' ? localStorage.getItem('qora_auth_token') : null;
  if (token) config.headers.set('Authorization', `Bearer ${token}`);
  return config;
});

export const QuantumAPI = {
  simulate: async (data: SimulateRequest): Promise<SimulateResponse> => {
    const response = await apiClient.post('/simulate', data);
    return response.data;
  },
  
  executeCode: async (code: string, framework: string, shots: number) => {
    try {
      const response = await apiClient.post('/execute-code', { code, framework, shots });
      return response.data;
    } catch (error: unknown) {
      if (axios.isAxiosError(error) && error.response?.data?.error) {
        throw error.response.data.error;
      }
      throw error;
    }
  },
  
  convert: async (data: string | CircuitSchema, targetFormat: string) => {
    const payload = typeof data === 'string' ? { code: data, target_format: targetFormat } : { circuit: data, target_format: targetFormat };
    const response = await apiClient.post('/convert', payload);
    return response.data;
  },
  
  analyze: async (circuit: CircuitSchema) => {
    const response = await apiClient.post('/analyze', { circuit: normalizeCircuit(circuit) });
    return response.data;
  },
  
  getBackends: async () => {
    const response = await apiClient.get('/backends');
    return response.data;
  },

  aiChat: async (query: string, circuit?: CircuitSchema, expectedBehavior?: string) => {
    const response = await apiClient.post('/ai/chat', {
      query,
      circuit: normalizeCircuit(circuit),
      expected_behavior: expectedBehavior,
    });
    return response.data;
  },

  aiDiagnose: async (circuit?: CircuitSchema, sourceCode?: string, expectedBehavior?: string) => {
    const response = await apiClient.post('/ai/diagnose', {
      circuit: normalizeCircuit(circuit),
      source_code: sourceCode,
      expected_behavior: expectedBehavior,
    });
    return response.data;
  },

  aiGenerate: async (prompt: string) => {
    const response = await apiClient.post('/ai/generate', { prompt });
    return response.data;
  },

  aiAnalyze: async (circuit: CircuitSchema) => {
    const response = await apiClient.post('/ai/analyze', { circuit: normalizeCircuit(circuit) });
    return response.data;
  },

  aiRepair: async (
    circuit: CircuitSchema,
    sourceCode?: string,
    expectedBehavior?: string,
    iteration: number = 1
  ) => {
    const response = await apiClient.post('/ai/repair', {
      circuit: normalizeCircuit(circuit),
      source_code: sourceCode,
      expected_behavior: expectedBehavior,
      iteration,
    });
    return response.data;
  },

  aiOptimize: async (circuit: CircuitSchema, level: number = 2) => {
    const response = await apiClient.post('/ai/optimize', {
      circuit: normalizeCircuit(circuit),
      level,
    });
    return response.data;
  },

  verifyCircuit: async (
    circuit: CircuitSchema,
    referenceCircuit?: CircuitSchema,
    expectedBehavior?: string
  ) => {
    const response = await apiClient.post('/circuits/verify', {
      circuit: normalizeCircuit(circuit),
      reference_circuit: normalizeCircuit(referenceCircuit),
      expected_behavior: expectedBehavior,
    });
    return response.data;
  },
};
