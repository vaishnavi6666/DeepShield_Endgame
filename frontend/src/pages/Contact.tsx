import { useState, FormEvent } from 'react';
import { Mail, MessageSquare, FileText, Sparkles } from 'lucide-react';
import { Card, CardContent } from '@/components/Card';
import { Button } from '@/components/Button';
import { Toast, ToastType } from '@/components/Toast';
import { generateContactAiResponse } from '@/lib/groq';

export default function Contact() {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);
  const [aiResponse, setAiResponse] = useState<string | null>(null);
  const [toast, setToast] = useState<{ type: ToastType; message: string } | null>(null);

  const showToast = (type: ToastType, message: string) => {
    setToast({ type, message });
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setLoading(true);
    setAiResponse(null);

    const trimmedName = name.trim();
    const trimmedEmail = email.trim();
    const trimmedMessage = message.trim();

    const forAi = [`Name: ${trimmedName}`, `Email: ${trimmedEmail}`, `Message:\n${trimmedMessage}`].join(
      '\n\n'
    );

    try {
      const reply = await generateContactAiResponse(forAi);
      setAiResponse(reply);
      showToast('success', 'Message sent successfully');
      setName('');
      setEmail('');
      setMessage('');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Something went wrong';
      showToast('error', msg);
    } finally {
      setLoading(false);
    }
  };

  const contacts = [
    {
      icon: Mail,
      title: 'Email',
      description: 'Send us an email',
      link: 'mailto:contact@deepfakeguard.ai',
      linkText: 'contact@deepfakeguard.ai',
    },
    {
      icon: FileText,
      title: 'Documentation',
      description: 'Read the docs',
      link: '#docs',
      linkText: 'Technical Documentation',
    },
  ];

  return (
    <div className="min-h-screen py-8 sm:py-12 bg-gradient-to-b from-background to-muted/30">
      <div className="container mx-auto px-4 sm:px-6">
        <div className="max-w-5xl mx-auto">
          <header className="text-center mb-8 sm:mb-12">
            <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-card mb-4 sm:mb-6">
              <MessageSquare className="w-4 h-4 text-primary shrink-0" />
              <span className="text-sm font-medium">Get in Touch</span>
            </div>
            <h1 className="text-3xl sm:text-4xl md:text-5xl font-bold mb-3 sm:mb-4">Contact Us</h1>
            <p className="text-base sm:text-lg text-muted-foreground max-w-2xl mx-auto px-1">
              Have questions, feedback, or collaboration ideas? Send a message and get an instant
              AI-generated professional reply. We do not save this form in our database; your text
              is only sent to Groq to produce the reply shown below.
            </p>
          </header>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-8 lg:gap-10 items-start">
            <div className="w-full max-w-xl mx-auto lg:mx-0 lg:max-w-none">
              <Card glass className="overflow-hidden">
                <CardContent className="pt-6 sm:pt-8 px-4 sm:px-6 pb-6 sm:pb-8">
                  <h2 className="text-xl sm:text-2xl font-bold mb-6">Send us a message</h2>
                  <form onSubmit={handleSubmit} className="space-y-4 sm:space-y-5">
                    <div>
                      <label htmlFor="contact-name" className="block text-sm font-medium mb-2">
                        Name
                      </label>
                      <input
                        id="contact-name"
                        type="text"
                        name="name"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        required
                        minLength={2}
                        maxLength={100}
                        disabled={loading}
                        autoComplete="name"
                        className="w-full px-4 py-3 rounded-lg bg-background border border-input text-base focus:ring-2 focus:ring-ring focus:border-ring disabled:opacity-60"
                        placeholder="Your name"
                      />
                    </div>
                    <div>
                      <label htmlFor="contact-email" className="block text-sm font-medium mb-2">
                        Email
                      </label>
                      <input
                        id="contact-email"
                        type="email"
                        name="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        required
                        maxLength={255}
                        disabled={loading}
                        autoComplete="email"
                        className="w-full px-4 py-3 rounded-lg bg-background border border-input text-base focus:ring-2 focus:ring-ring focus:border-ring disabled:opacity-60"
                        placeholder="your@email.com"
                      />
                    </div>
                    <div>
                      <label htmlFor="contact-message" className="block text-sm font-medium mb-2">
                        Message
                      </label>
                      <textarea
                        id="contact-message"
                        name="message"
                        value={message}
                        onChange={(e) => setMessage(e.target.value)}
                        required
                        minLength={10}
                        maxLength={2000}
                        rows={6}
                        disabled={loading}
                        className="w-full px-4 py-3 rounded-lg bg-background border border-input text-base focus:ring-2 focus:ring-ring focus:border-ring resize-y min-h-[140px] disabled:opacity-60"
                        placeholder="How can we help?"
                      />
                    </div>

                    <Button
                      type="submit"
                      className="w-full"
                      size="lg"
                      loading={loading}
                      disabled={loading}
                      aria-busy={loading}
                    >
                      Send message
                    </Button>
                  </form>

                  {aiResponse && (
                    <div className="mt-8 pt-6 border-t border-border/60">
                      <div className="flex items-center gap-2 text-sm font-semibold text-primary mb-3">
                        <Sparkles className="w-4 h-4 shrink-0" />
                        AI-generated reply
                      </div>
                      <div className="rounded-xl bg-muted/50 border border-border/80 p-4 sm:p-5 text-sm sm:text-base leading-relaxed whitespace-pre-wrap text-foreground">
                        {aiResponse}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>

            <div className="w-full max-w-xl mx-auto lg:max-w-none space-y-4 sm:space-y-6">
              {contacts.map((contact, idx) => (
                <Card key={idx} className="hover:scale-[1.02] transition-transform duration-200">
                  <CardContent className="pt-6 px-4 sm:px-6">
                    <div className="flex items-start gap-4">
                      <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-xl bg-gradient-hero flex items-center justify-center shrink-0">
                        <contact.icon className="w-5 h-5 sm:w-6 sm:h-6 text-white" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <h3 className="text-lg sm:text-xl font-bold mb-1">{contact.title}</h3>
                        <p className="text-sm text-muted-foreground mb-2">{contact.description}</p>
                        <a
                          href={contact.link}
                          className="text-primary hover:underline text-sm font-medium break-all"
                        >
                          {contact.linkText}
                        </a>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          </div>
        </div>
      </div>

      {toast && (
        <Toast type={toast.type} message={toast.message} onClose={() => setToast(null)} />
      )}
    </div>
  );
}
