import Link from "next/link";

export default function SignUp() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="bg-panels p-8 rounded-3xl shadow-lg w-full max-w-md border border-slate-200">
        <h2 className="text-2xl font-bold text-textMain mb-6 text-center">Create an Account</h2>
        <form className="flex flex-col gap-4">
          <div>
            <label className="block text-sm font-medium text-slate-500 mb-1">Name</label>
            <input type="text" className="w-full bg-background border border-slate-200 rounded-md p-2 text-textMain focus:outline-none focus:border-blue-500" placeholder="Jane Doe" />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-500 mb-1">Email</label>
            <input type="email" className="w-full bg-background border border-slate-200 rounded-md p-2 text-textMain focus:outline-none focus:border-blue-500" placeholder="user@example.com" />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-500 mb-1">Password</label>
            <input type="password" className="w-full bg-background border border-slate-200 rounded-md p-2 text-textMain focus:outline-none focus:border-blue-500" placeholder="••••••••" />
          </div>
          <button type="button" className="mt-4 w-full bg-purple-700 text-white font-semibold py-2 rounded-md hover:bg-blue-700 transition-colors">
            Sign Up
          </button>
        </form>
        <p className="mt-4 text-center text-sm text-slate-500">
          Already have an account? <Link href="/auth/login" className="text-blue-700 hover:text-blue-300">Log in</Link>
        </p>
      </div>
    </div>
  );
}
