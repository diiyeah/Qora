import React from 'react';
export function QuantumReveal({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <div className={`quantum-reveal ${className}`}>{children}</div>;
}
