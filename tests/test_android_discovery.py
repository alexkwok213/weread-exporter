"""Android cache discovery: chapter path mapping for EPUB-flavoured packages."""
import unittest

import worker


class AndroidChapterPathsTest(unittest.TestCase):
    def test_nested_chapter_paths_are_kept(self):
        # 芯片战争 / 语言的突破 store chapters as Text/Section0001_0001.xhtml;
        # dropping anything containing "/" made every chapter look absent.
        files = ['Text/cover.xhtml', 'Text/Section0001_0001.xhtml']
        self.assertEqual(worker.android_chapter_paths(files),
                         ['0/Text/cover.xhtml', '0/Text/Section0001_0001.xhtml'])

    def test_flat_names_still_work(self):
        self.assertEqual(worker.android_chapter_paths(['text00000.html']),
                         ['0/text00000.html'])

    def test_escapes_absolute_and_remote_are_dropped(self):
        files = ['../secret.xhtml', 'Text/../../escape.xhtml', '/etc/passwd',
                 'https://example.com/a.xhtml', '', '   ', None, 42]
        self.assertEqual(worker.android_chapter_paths(files), [])
        for path in worker.android_chapter_paths(files + ['Text/a.xhtml']):
            self.assertNotIn('..', path.split('/'))
            self.assertEqual(path, '0/Text/a.xhtml')

    def test_backslashes_are_normalised(self):
        self.assertEqual(worker.android_chapter_paths(['Text\\cover.xhtml']),
                         ['0/Text/cover.xhtml'])

    def test_empty_and_none_input(self):
        self.assertEqual(worker.android_chapter_paths([]), [])
        self.assertEqual(worker.android_chapter_paths(None), [])


if __name__ == '__main__':
    unittest.main()
