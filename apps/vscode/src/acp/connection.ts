/**
 * The client side of an ACP connection (Agent Client Protocol v1): newline-delimited JSON-RPC 2.0
 * over the stdio of `hermes acp`, which this client runs on the server through ssh. The agent
 * executes its tools on the Hermes host, so this client offers it no file-system or terminal
 * methods and declines any it is asked for.
 */

export const ACP_PROTOCOL_VERSION = 1

export interface Wire {
  onClose(listener: (reason: string) => void): void
  onData(listener: (chunk: string) => void): void
  write(line: string): void
}

interface RpcMessage {
  error?: { code: number; message: string }
  id?: null | number | string
  method?: string
  params?: unknown
  result?: unknown
}

export type RequestHandler = (params: unknown) => Promise<unknown>
export type NotificationHandler = (params: unknown) => void

export class AcpError extends Error {
  constructor(
    message: string,
    readonly code?: number
  ) {
    super(message)
  }
}

const METHOD_NOT_FOUND = -32601
const INTERNAL_ERROR = -32603

export class AcpConnection {
  private buffer = ''
  private closed: null | string = null
  private nextId = 1
  private readonly notifications = new Map<string, NotificationHandler>()
  private readonly pending = new Map<number, { reject: (error: Error) => void; resolve: (value: unknown) => void }>()
  private readonly requests = new Map<string, RequestHandler>()

  constructor(private readonly wire: Wire) {
    wire.onData(chunk => this.receive(chunk))
    wire.onClose(reason => this.close(reason))
  }

  /** Handle a request the agent sends to the client. */
  onRequest(method: string, handler: RequestHandler): void {
    this.requests.set(method, handler)
  }

  onNotification(method: string, handler: NotificationHandler): void {
    this.notifications.set(method, handler)
  }

  request<T>(method: string, params: unknown): Promise<T> {
    if (this.closed !== null) {
      return Promise.reject(new AcpError(`the connection is closed: ${this.closed}`))
    }

    const id = this.nextId++

    return new Promise<T>((resolve, reject) => {
      this.pending.set(id, { reject, resolve: value => resolve(value as T) })
      this.send({ id, method, params })
    })
  }

  notify(method: string, params: unknown): void {
    if (this.closed === null) {
      this.send({ method, params })
    }
  }

  private send(message: RpcMessage): void {
    this.wire.write(`${JSON.stringify({ jsonrpc: '2.0', ...message })}\n`)
  }

  private receive(chunk: string): void {
    this.buffer += chunk

    for (let end = this.buffer.indexOf('\n'); end >= 0; end = this.buffer.indexOf('\n')) {
      const line = this.buffer.slice(0, end).trim()
      this.buffer = this.buffer.slice(end + 1)

      // A login shell's banner or a stray log line on stdout is not a frame.
      if (line.startsWith('{')) {
        this.dispatch(line)
      }
    }
  }

  private dispatch(line: string): void {
    let message: RpcMessage

    try {
      message = JSON.parse(line) as RpcMessage
    } catch {
      return
    }

    if (message.method === undefined) {
      this.settle(message)
    } else if (message.id === undefined || message.id === null) {
      this.notifications.get(message.method)?.(message.params)
    } else {
      void this.answer(message.id, message.method, message.params)
    }
  }

  private settle(message: RpcMessage): void {
    const waiter = typeof message.id === 'number' ? this.pending.get(message.id) : undefined

    if (!waiter) {
      return
    }

    this.pending.delete(message.id as number)

    if (message.error) {
      waiter.reject(new AcpError(message.error.message, message.error.code))
    } else {
      waiter.resolve(message.result)
    }
  }

  private async answer(id: number | string, method: string, params: unknown): Promise<void> {
    const handler = this.requests.get(method)

    if (!handler) {
      this.send({ error: { code: METHOD_NOT_FOUND, message: `${method} is not offered by this client` }, id })

      return
    }

    try {
      this.send({ id, result: await handler(params) })
    } catch (error) {
      this.send({ error: { code: INTERNAL_ERROR, message: error instanceof Error ? error.message : String(error) }, id })
    }
  }

  private close(reason: string): void {
    if (this.closed !== null) {
      return
    }

    this.closed = reason

    for (const waiter of this.pending.values()) {
      waiter.reject(new AcpError(`the connection closed: ${reason}`))
    }

    this.pending.clear()
  }
}
