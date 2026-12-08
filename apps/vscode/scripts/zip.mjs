// A minimal ZIP writer (deflate, no ZIP64): a .vsix is a ZIP, and packaging one is all this is for.
import { crc32, deflateRawSync } from 'node:zlib'

const DOS_EPOCH = { date: (1 << 5) | 1, time: 0 } // 1980-01-01: archives are byte-reproducible

/** @param {{ data: Buffer, name: string }[]} entries */
export function zip(entries) {
  const chunks = []
  const central = []
  let offset = 0

  for (const { data, name } of entries) {
    const nameBytes = Buffer.from(name, 'utf8')
    const packed = deflateRawSync(data, { level: 9 })
    const header = Buffer.alloc(30)

    header.writeUInt32LE(0x04034b50, 0)
    header.writeUInt16LE(20, 4) // version needed
    header.writeUInt16LE(0x0800, 6) // UTF-8 names
    header.writeUInt16LE(8, 8) // deflate
    header.writeUInt16LE(DOS_EPOCH.time, 10)
    header.writeUInt16LE(DOS_EPOCH.date, 12)
    header.writeUInt32LE(crc32(data), 14)
    header.writeUInt32LE(packed.length, 18)
    header.writeUInt32LE(data.length, 22)
    header.writeUInt16LE(nameBytes.length, 26)

    const record = Buffer.alloc(46)

    record.writeUInt32LE(0x02014b50, 0)
    record.writeUInt16LE(20, 4) // version made by
    header.copy(record, 6, 4, 30) // version needed … name length, the same fields in the same order
    record.writeUInt32LE(offset, 42)

    chunks.push(header, nameBytes, packed)
    central.push(record, nameBytes)
    offset += header.length + nameBytes.length + packed.length
  }

  const directory = Buffer.concat(central)
  const end = Buffer.alloc(22)

  end.writeUInt32LE(0x06054b50, 0)
  end.writeUInt16LE(entries.length, 8)
  end.writeUInt16LE(entries.length, 10)
  end.writeUInt32LE(directory.length, 12)
  end.writeUInt32LE(offset, 16)

  return Buffer.concat([...chunks, directory, end])
}
