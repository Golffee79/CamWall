import json
import unittest
from unittest.mock import Mock
from camwall.dvrip_transport import HEADER, MonitorCamera, recv_exact

class TransportTests(unittest.TestCase):
    def test_fragmented_header(self):
        s=Mock()
        s.recv.side_effect=[b'12',b'3',b'456']
        self.assertEqual(recv_exact(s,6,1),b'123456')
    def test_eof(self):
        s=Mock()
        s.recv.side_effect=[b'12',b'']
        with self.assertRaises(EOFError): recv_exact(s,6,1)
    def test_timeout(self):
        s=Mock()
        s.recv.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError): recv_exact(s,6,1)
    def test_oversized(self):
        s=Mock()
        with self.assertRaises(ValueError): recv_exact(s,17*1024*1024,1)
        s.recv.assert_not_called()
    def test_command_and_fragmented_response(self):
        c=MonitorCamera('127.0.0.1')
        c.socket=Mock()
        payload=json.dumps({'Ret':100}).encode()+b'\n\x00'
        header=HEADER.pack(255,0,42,0,0,0,1000,len(payload))
        c.socket.recv.side_effect=[header[:8],header[8:],payload[:3],payload[3:]]
        c.socket_recv=lambda n:recv_exact(c.socket,n,1)
        self.assertEqual(c.send(1000,{}),{'Ret':100})
        self.assertEqual(c.session,42)
        c.send(1410,{},wait_response=False)
        self.assertEqual(c.socket.recv.call_count,4)
        c.socket.recv.side_effect=[HEADER.pack(255,0,42,0,0,0,1007,len(payload)),payload]
        c.keep_alive()
        self.assertIsNone(c.alive)
        self.assertGreater(c._next_keepalive,0)
        c.close()


    def test_keepalive_reply_does_not_enter_media_parser(self):
        c=MonitorCamera('127.0.0.1')
        c.socket=Mock()
        c.timeout=1
        c._pending_length=None
        c._next_keepalive=0
        response=b'{"Ret":100}'+bytes([10,0])
        control=HEADER.pack(255,0,1,0,0,0,1007,len(response))
        body=b'v'*20
        media=HEADER.pack(255,0,1,0,0,0,1412,len(body))
        c.socket.recv.side_effect=[control,response,media,body]
        self.assertEqual(c.receive_with_timeout(20),media)
        self.assertEqual(c.receive_with_timeout(20),body)
        self.assertEqual(c.socket.sendall.call_count,1)

    def test_rejected_keepalive_is_not_a_video_packet(self):
        c=MonitorCamera('127.0.0.1')
        c.socket=Mock()
        c.timeout=1
        c._pending_length=None
        c._next_keepalive=float("inf")
        response=b'{"Ret":101}'+bytes([10,0])
        c.socket.recv.side_effect=[HEADER.pack(255,0,1,0,0,0,1007,len(response)),response]
        with self.assertRaises(ConnectionError):
            c.receive_with_timeout(20)
