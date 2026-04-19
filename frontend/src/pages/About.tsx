import { Link } from 'react-router-dom';
import { Shield, ArrowRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Card, CardContent } from '@/components/Card';

export default function About() {
  return (
    <div className="container mx-auto px-4 py-12 max-w-3xl">
      <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-card mb-6">
        <Shield className="w-4 h-4 text-primary" />
        <span className="text-sm font-medium">About DeepShield</span>
      </div>
      <h1 className="text-3xl sm:text-4xl font-bold mb-4">About</h1>
      <p className="text-muted-foreground text-lg mb-8">
        DeepShield helps you analyze video and audio for signs of synthetic manipulation, and
        supports optional audio watermarking for integrity workflows.
      </p>
      <Card>
        <CardContent className="pt-6 space-y-4 text-muted-foreground">
          <p>
            The stack combines deep learning models (including ResNeXt-style encoders and temporal
            modeling) with a practical web interface for uploads, settings, and results.
          </p>
          <p>
            This project is intended for research, education, and responsible media verification.
            Results are probabilistic and should not be the sole basis for high-stakes decisions
            without additional evidence and expert review.
          </p>
        </CardContent>
      </Card>
      <div className="mt-10 flex flex-wrap gap-4">
        <Link
          to="/video"
          className={cn(
            'inline-flex items-center justify-center rounded-xl font-medium px-8 py-4 text-lg',
            'bg-gradient-hero animate-gradient-shift text-white shadow-lg hover:shadow-xl transform hover:scale-105'
          )}
        >
          Try video detection <ArrowRight className="w-4 h-4 ml-2" />
        </Link>
        <Link
          to="/"
          className={cn(
            'inline-flex items-center justify-center rounded-xl font-medium px-8 py-4 text-lg',
            'border-2 border-primary text-primary hover:bg-primary hover:text-primary-foreground'
          )}
        >
          Return home
        </Link>
      </div>
    </div>
  );
}
