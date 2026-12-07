import Link from "next/link";

export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-8 bg-transparent text-textMain">
      <h1 className="text-6xl font-bold mb-8 bg-clip-text text-transparent bg-gradient-to-r from-blue-400 to-purple-600">
        QORA
      </h1>
      <p className="text-xl mb-12 text-muted">
        Interactive Quantum Learning Platform
      </p>
      
      <div className="flex gap-4">
        <Link href="/learning" className="px-6 py-3 rounded-full text-white bg-purple-700 hover:bg-blue-700 transition-colors">
          Learning Mode
        </Link>
        <Link href="/development" className="px-6 py-3 rounded-full text-white bg-purple-600 hover:text-white bg-purple-700 transition-colors">
          Development Mode
        </Link>
      </div>

      <div className="mt-12 flex gap-4 text-sm text-gray-400">
        <Link href="/auth/login" className="hover:text-primary transition-colors">Login</Link>
        <Link href="/auth/signup" className="hover:text-primary transition-colors">Sign Up</Link>
      </div>
    </main>
  );
}
