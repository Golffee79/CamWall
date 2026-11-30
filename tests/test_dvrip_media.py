import struct
import unittest
from camwall.dvrip_media import MediaAssembler, FrameQueue, MediaFrame, MAX_FRAME

def key(data, length=None, codec=2):
    return bytes.fromhex('000001fc')+struct.pack('<BBBBII',codec,8,80,45,0,len(data) if length is None else length)+data

def delta(data):
    return bytes.fromhex('000001fd')+struct.pack('<I',len(data))+data

class MediaTests(unittest.TestCase):
    def test_fragmented_keyframe_with_control_message(self):
        a=MediaAssembler()
        self.assertIsNone(a.feed(1412,key(b'ab',4)))
        self.assertIsNone(a.feed(1007,b'{"Ret":100}'))
        self.assertEqual(a.feed(1412,b'cd'),MediaFrame(b'abcd','h264',True))
        self.assertEqual(a.feed(1412,delta(b'ef')),MediaFrame(b'ef','h264',False))

    def test_invalid_frame_lengths(self):
        a=MediaAssembler()
        self.assertIsNone(a.feed(1412,key(b'a',MAX_FRAME+1)))
        self.assertIsNone(a.feed(1412,key(b'abc',2)))
        self.assertIsNone(a.pending)

    def test_unknown_codec(self):
        a=MediaAssembler()
        self.assertIsNone(a.feed(1412,key(b'ab',codec=1)))
        self.assertIsNone(a.feed(1412,delta(b'cd')))

    def test_queue_overflow_waits_for_keyframe(self):
        q=FrameQueue(max_frames=2,max_bytes=8)
        k=MediaFrame(b'ab','h264',True)
        p=MediaFrame(b'cd','h264',False)
        q.push(p)
        self.assertEqual(q.size,0)
        q.push(k); q.push(p); q.push(p)
        self.assertEqual(q.size,0)
        q.push(p); q.push(k)
        self.assertEqual(q.pop(),(1,k))
        q.close()
        self.assertIsNone(q.pop())

    def test_byte_budget(self):
        q=FrameQueue(max_frames=10,max_bytes=4)
        q.push(MediaFrame(b'abc','h264',True))
        q.push(MediaFrame(b'de','h264',False))
        self.assertEqual(q.size,0)
        q.push(MediaFrame(b'12345','h264',True))
        self.assertEqual(q.size,0)

    def test_truncated_frame_requires_new_keyframe(self):
        a=MediaAssembler()
        self.assertEqual(a.feed(1412,key(b"good")),MediaFrame(b"good","h264",True))
        self.assertIsNone(a.feed(1412,key(b"partial",100)))
        self.assertIsNone(a.feed(1412,delta(b"dependent")))
        self.assertEqual(a.generation,1)
        self.assertIsNone(a.feed(1412,delta(b"next")))
        self.assertEqual(a.feed(1412,key(b"new")),MediaFrame(b"new","h264",True))
        self.assertEqual(a.feed(1412,delta(b"ok")),MediaFrame(b"ok","h264",False))

    def test_audio_header_does_not_discard_fragmented_video(self):
        a=MediaAssembler()
        self.assertIsNone(a.feed(1412,key(b"ab",4)))
        self.assertIsNone(a.feed(1412,bytes.fromhex("000001fa")+b"\x0e\x00\x02\x00"+b"xy"))
        self.assertEqual(a.feed(1412,b"cd"),MediaFrame(b"abcd","h264",True))

    def test_invalidation_discards_old_generation(self):
        q=FrameQueue()
        k=MediaFrame(b"key","h264",True)
        p=MediaFrame(b"delta","h264",False)
        q.push(k);q.push(p)
        q.invalidate()
        q.push(p)
        self.assertEqual(q.size,0)
        q.push(k)
        self.assertEqual(q.pop(),(1,k))
